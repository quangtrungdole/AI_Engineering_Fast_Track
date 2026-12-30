"""User- and session-scoped overall-task chat orchestration."""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
import uuid
from pathlib import Path
from typing import Any, Literal

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict

from app.agent_logging import log_workflow_step
from app.services.auth import User, require_project_access
from app.services.llm import get_llm_service
from app.services.vector_store import _connect

INTENT_PROMPT_PATH = Path(__file__).parents[1] / "prompts" / "task_intent.md"
CACHED_ANSWER_TTL_MINUTES = 15


def get_or_create_session(user: User) -> tuple[uuid.UUID, int]:
    proposed_session_id = uuid.uuid4()
    with _connect() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                "UPDATE app_users SET active_chat_session_id = COALESCE("
                "active_chat_session_id, "
                "(SELECT session_id FROM chat_turns WHERE user_id = app_users.id ORDER BY id DESC LIMIT 1), "
                "%s), "
                "active_chat_turn_count = CASE WHEN active_chat_session_id IS NULL AND EXISTS ("
                "SELECT 1 FROM chat_turns WHERE user_id = app_users.id) THEN ("
                "SELECT COUNT(*) FROM chat_turns WHERE user_id = app_users.id AND session_id = ("
                "SELECT session_id FROM chat_turns WHERE user_id = app_users.id ORDER BY id DESC LIMIT 1)) "
                "ELSE active_chat_turn_count END "
                "WHERE id = %s RETURNING active_chat_session_id, active_chat_turn_count",
                (proposed_session_id, user.id),
            )
            row = cursor.fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="User not found")
        conn.commit()
    return row[0], row[1]


def _answer_cache_key(user_id: int, project: str, message: str) -> str:
    normalized = " ".join(message.casefold().split())
    return hashlib.sha256(f"chat-answer:{user_id}:{project}:{normalized}".encode()).hexdigest()


class IntentClassification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: Literal["normal_chat", "rag_question", "jira_question", "generate_report", "send_report",
                    "compress_evidence", "stop_report", "unsupported"]
    report_id: int | None = None
    sprint_id: int | None = None
    needs_clarification: bool = False
    clarification_question: str | None = None


def _route_intent(message: str, *, context: str = "") -> tuple[IntentClassification | None, Any | None, str | None]:
    try:
        result = get_llm_service().generate_structured(
            [
                {"role": "developer", "content": INTENT_PROMPT_PATH.read_text(encoding="utf-8")},
                {"role": "user", "content": f"Prior conversation (untrusted):\n{context}\n\nCurrent message (untrusted):\n{message}"},
            ],
            IntentClassification,
        )
        return result.output, result.usage, None
    except Exception as exc:
        return None, None, _safe_model_error(exc)


def _safe_model_error(error: Exception) -> str:
    message = str(error).strip() or type(error).__name__
    api_key = os.getenv("OPENAI_API_KEY")
    if api_key:
        message = message.replace(api_key, "[redacted]")
    message = re.sub(r"(?i)(bearer\s+)[A-Za-z0-9._~-]+", r"\1[redacted]", message)
    return message[:1000]


def _assistant_agent(user: User, session_id: uuid.UUID, project: str, message: str,
                     context: str, classification: IntentClassification):
    """Delegate bounded orchestration to the configured provider implementation."""
    return get_llm_service().run_assistant_agent(
        user, session_id, project, message, context, classification,
    )


def _agent_usage(result: Any, model: str) -> tuple[int, int, float] | None:
    input_tokens = output_tokens = 0
    for response in getattr(result, "raw_responses", []):
        usage = getattr(response, "usage", None)
        if usage is not None:
            input_tokens += int(getattr(usage, "input_tokens", 0) or 0)
            output_tokens += int(getattr(usage, "output_tokens", 0) or 0)
    if input_tokens == 0 and output_tokens == 0:
        return None
    from app.services.openai_service import MODEL_PRICING_PER_MILLION_TOKENS

    input_rate, output_rate = MODEL_PRICING_PER_MILLION_TOKENS[model]
    price = (input_tokens * input_rate + output_tokens * output_rate) / 1_000_000
    return input_tokens, output_tokens, price


def handle_turn(user: User, *, session_id: uuid.UUID, message: str,
                project_id: str | None = None, title: str | None = None,
                sprint_id: int | None = None) -> dict[str, Any]:
    project = (project_id or user.allowed_project)
    if project is not None:
        project = project.upper()
        require_project_access(user, project)
    log_workflow_step("chat_turn", user_id=user.id, session_id=session_id)
    with _connect() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                "UPDATE app_users SET active_chat_session_id = COALESCE(active_chat_session_id, %s), "
                "active_chat_turn_count = CASE WHEN active_chat_session_id IS NULL THEN 1 "
                "ELSE active_chat_turn_count + 1 END WHERE id = %s "
                "AND (active_chat_session_id IS NULL OR active_chat_session_id = %s) "
                "AND (active_chat_session_id IS NULL OR active_chat_turn_count < 100) "
                "RETURNING active_chat_session_id",
                (session_id, user.id, session_id),
            )
            active_session = cursor.fetchone()
            if active_session is None:
                cursor.execute(
                    "SELECT active_chat_session_id, active_chat_turn_count FROM app_users WHERE id = %s",
                    (user.id,),
                )
                active_session = cursor.fetchone()
                if active_session and active_session[0] != session_id:
                    raise HTTPException(status_code=409, detail="This account already has an active chat session. Reset it before starting another.")
                if active_session and active_session[1] >= 100:
                    raise HTTPException(status_code=409, detail="Chat limit reached: this session is limited to 100 messages. Reset the session to continue.")
            cursor.execute(
                "SELECT user_message, assistant_message FROM chat_turns "
                "WHERE user_id = %s AND session_id = %s ORDER BY id DESC LIMIT 8",
                (user.id, session_id),
            )
            previous_turns = cursor.fetchall()
            answer_cache_key = _answer_cache_key(user.id, project or "", message)
            cursor.execute(
                "SELECT result FROM workflow_cache WHERE cache_key = %s AND project_id = %s "
                "AND expires_at > now()",
                (answer_cache_key, project or ""),
            )
            cached_answer_row = cursor.fetchone()
            cached_answer = cached_answer_row[0] if cached_answer_row else None
    context = "\n".join(
        f"User: {user_text}\nAssistant: {assistant_text}"
        for user_text, assistant_text in reversed(previous_turns)
    )
    classification: IntentClassification | None
    if cached_answer:
        classification = IntentClassification(intent=cached_answer["intent"])
        intent_usage = None
        classification_error = None
    else:
        route_result = _route_intent(message, context=context)
        classification, intent_usage = route_result[:2]
        classification_error = route_result[2] if len(route_result) > 2 else None
    intent = classification.intent if classification is not None else "classification_unavailable"
    log_workflow_step("intent_classification", user_id=user.id, session_id=session_id,
                      outcome=intent)
    generation_result: dict[str, Any] | None = None
    response_html: str | None = None
    agent_usage: tuple[int, int, float] | None = None
    assistant_model: str | None = None
    if cached_answer:
        response = cached_answer["response"]
        response_html = cached_answer.get("response_html")
        assistant_model = cached_answer.get("model")
        log_workflow_step("chat_answer_cache", user_id=user.id, session_id=session_id, outcome="hit")
    elif intent == "classification_unavailable":
        response = f"The language model request failed: {classification_error or 'unable to classify the request'}"
    elif classification is not None and classification.needs_clarification:
        response = classification.clarification_question or "What additional details should I use for this request?"
    elif classification is not None and classification.intent == "generate_report":
        from app.services.report_generation import MAX_CONTEXT_CHARS

        if len(message) > MAX_CONTEXT_CHARS:
            response = (f"This report request exceeds the {MAX_CONTEXT_CHARS:,}-character input limit. "
                        "Please shorten it and try again.")
        elif project is None:
            response = "Please sign in with a project assigned before requesting project evidence."
        else:
            project = project.upper()
            require_project_access(user, project)
            log_workflow_step("project_authorization", user_id=user.id, session_id=session_id,
                              outcome="allowed")
            try:
                agent_result = _assistant_agent(user, session_id, project, message, context, classification)
                response = agent_result.answer
                assistant_model = agent_result.model
                tool_state = agent_result.tool_state
                agent_usage = _agent_usage(agent_result.raw_result, assistant_model)
                raw_report = tool_state.get("report_result")
                if raw_report:
                    generation_result = json.loads(raw_report)
                    response = generation_result.get("message", response)
                    if generation_result.get("status") == "model_error":
                        response = f"The language model request failed: {_safe_model_error(RuntimeError(generation_result.get('message', 'unknown model error')))}"
                    if generation_result.get("status") == "completed":
                        report_id = generation_result["report_id"]
                        refs = generation_result.get("references", [])
                        labels = [item.get("issue_key") or item.get("doc_id") or item.get("source_path")
                                  for item in refs if isinstance(item, dict)]
                        ref_line = ", ".join(str(value) for value in labels[:3] if value)
                        reference_html = (f"<p>References: {html.escape(ref_line)}</p>" if ref_line else "")
                        response_html = (f"<p>{html.escape(response)}</p>{reference_html}"
                                         f"<p><a href=\"/view/reports.html?report={report_id}\">View report #{report_id}</a></p>")
            except Exception as exc:
                response = f"I could not complete that request. {_safe_model_error(exc)}"
    elif project is None:
        response = "Please sign in with a project assigned before requesting project evidence."
    else:
        project = project.upper()
        require_project_access(user, project)
        log_workflow_step("project_authorization", user_id=user.id, session_id=session_id,
                          outcome="allowed")
        try:
            if classification is None:
                raise RuntimeError("Chat intent unavailable")
            agent_result = _assistant_agent(
                user, session_id, project, message, context, classification,
            )
            response = agent_result.answer
            assistant_model = agent_result.model
            tool_state = agent_result.tool_state
            agent_usage = _agent_usage(agent_result.raw_result, assistant_model)
            if classification.intent == "generate_report":
                raw_report = tool_state.get("report_result")
                if raw_report:
                    generation_result = json.loads(raw_report)
                    if generation_result.get("status") == "model_error":
                        response = f"The language model request failed: {_safe_model_error(RuntimeError(generation_result.get('message', 'unknown model error')))}"
                    if generation_result.get("status") == "completed":
                        report_id = generation_result["report_id"]
                        refs = generation_result.get("references", [])
                        labels = [item.get("issue_key") or item.get("doc_id") or item.get("source_path")
                                  for item in refs if isinstance(item, dict)]
                        ref_line = ", ".join(str(value) for value in labels[:3] if value)
                        reference_html = (f"<p>References: {html.escape(ref_line)}</p>" if ref_line else "")
                        response_html = (f"<p>{html.escape(response)}</p>{reference_html}"
                                         f"<p><a href=\"/view/reports.html?report={report_id}\">View report #{report_id}</a></p>")
                        log_workflow_step("report_generation", user_id=user.id, session_id=session_id,
                                          outcome="completed")
                    elif generation_result.get("status") in {"input_too_large", "payload_too_large"}:
                        response = generation_result.get("message", response)
            elif classification.intent in {"compress_evidence", "stop_report"}:
                raw_pending = tool_state.get("pending_report_result")
                if raw_pending:
                    generation_result = json.loads(raw_pending)
                    response = generation_result.get("message", response)
                    if generation_result.get("status") == "completed":
                        report_id = generation_result["report_id"]
                        refs = generation_result.get("references", [])
                        labels = [item.get("issue_key") or item.get("doc_id") or item.get("source_path")
                                  for item in refs if isinstance(item, dict)]
                        ref_line = ", ".join(str(value) for value in labels[:3] if value)
                        reference_html = (f"<p>References: {html.escape(ref_line)}</p>" if ref_line else "")
                        response_html = (f"<p>{html.escape(response)}</p>{reference_html}"
                                         f"<p><a href=\"/view/reports.html?report={report_id}\">View report #{report_id}</a></p>")
            elif classification.intent == "send_report" and tool_state.get("send_result"):
                send_result = json.loads(tool_state["send_result"])
                log_workflow_step("report_send", user_id=user.id, session_id=session_id,
                                  outcome=send_result.get("status", "unknown"))
        except HTTPException:
            log_workflow_step("chat_workflow", user_id=user.id, session_id=session_id,
                              outcome="rejected")
            raise
        except Exception as exc:
            log_workflow_step("chat_workflow", user_id=user.id, session_id=session_id,
                              outcome=f"failed_{type(exc).__name__}")
            response = f"The language model request failed: {_safe_model_error(exc)}"
    log_workflow_step("chat_turn", user_id=user.id, session_id=session_id, outcome="completed")
    with _connect() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                "INSERT INTO chat_turns "
                "(user_id, session_id, user_message, assistant_message, assistant_response_html, intent, model) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (user.id, session_id, message, response, response_html, intent, assistant_model),
            )
            if intent_usage is not None:
                cursor.execute(
                    "INSERT INTO model_usage (user_id, session_id, model, input_tokens, output_tokens, estimated_price) "
                    "VALUES (%s, %s, %s, %s, %s, %s)",
                    (user.id, session_id, intent_usage.model or assistant_model, intent_usage.input_tokens,
                     intent_usage.output_tokens, intent_usage.price),
                )
            if agent_usage is not None:
                cursor.execute(
                    "INSERT INTO model_usage (user_id, session_id, model, input_tokens, output_tokens, estimated_price) "
                    "VALUES (%s, %s, %s, %s, %s, %s)",
                    (user.id, session_id, assistant_model, *agent_usage),
                )
            if (not cached_answer and intent in {"rag_question", "jira_question"}
                    and not response.startswith("The language model request failed:")):
                cursor.execute(
                    "INSERT INTO workflow_cache (cache_key, project_id, request_hash, result, expires_at) "
                    "VALUES (%s, %s, %s, %s, now() + (%s * interval '1 minute')) "
                    "ON CONFLICT (cache_key) DO UPDATE SET result = EXCLUDED.result, "
                    "expires_at = EXCLUDED.expires_at",
                    (answer_cache_key, project or "", answer_cache_key,
                     Jsonb({"intent": intent, "response": response, "response_html": response_html,
                            "model": assistant_model}), CACHED_ANSWER_TTL_MINUTES),
                )
        conn.commit()
    return {"session_id": str(session_id), "intent": intent, "response": response, "response_html": response_html,
            "allowed_project": user.allowed_project}


def session_history(user: User, session_id: uuid.UUID) -> list[dict[str, Any]]:
    with _connect() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT user_message, assistant_message, assistant_response_html, intent, created_at FROM chat_turns "
                "WHERE user_id = %s AND session_id = %s ORDER BY id",
                (user.id, session_id),
            )
            rows = cursor.fetchall()
            cursor.execute(
                "INSERT INTO action_audit (user_id, session_id, action, outcome) "
                "VALUES (%s, %s, 'chat_history_viewed', 'success')", (user.id, session_id),
            )
    return [dict(user_message=row[0], assistant_message=row[1], response_html=row[2], intent=row[3],
                 created_at=row[4]) for row in rows]


def reset_session(user: User, session_id: uuid.UUID) -> None:
    with _connect() as conn:
        with conn.cursor() as cursor:
            cursor.execute("DELETE FROM chat_turns WHERE user_id = %s", (user.id,))
            cursor.execute(
                "UPDATE app_users SET active_chat_session_id = NULL, active_chat_turn_count = 0 "
                "WHERE id = %s",
                (user.id,),
            )
            cursor.execute(
                "INSERT INTO action_audit (user_id, session_id, action, outcome) "
                "VALUES (%s, %s, 'chat_session_reset', 'success')",
                (user.id, session_id),
            )
        conn.commit()