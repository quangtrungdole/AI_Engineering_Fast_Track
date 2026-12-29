"""Synchronous, project-scoped evidence collection for chat report requests."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import sys
import time
import uuid
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import BaseModel, ConfigDict, Field
from psycopg.types.json import Jsonb

from app.services import report_service
from app.services.auth import User, require_project_access
from app.services.vector_store import _connect

logger = logging.getLogger(__name__)
MAX_CONTEXT_CHARS = 12_000
EVIDENCE_TIMEOUT_SECONDS = 120
CACHE_TTL_MINUTES = 15
MAX_REPORT_PAYLOAD_CHARS = 60_000
MAX_EVIDENCE_COMPRESSION_INPUT_CHARS = 120_000
REPORT_PROMPT_PATH = Path(__file__).parents[1] / "prompts" / "weekly_report.md"


class WeeklyReportDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    progress: str = Field(min_length=1)
    completed_work: list[str]
    blockers: list[str]
    risks: list[str]
    next_steps: list[str]
    sources: list[str]
    uncertain_facts: list[str]


def _store_cache_result(key: str, project_id: str, result: dict[str, Any]) -> None:
    with _connect() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                "INSERT INTO workflow_cache (cache_key, project_id, request_hash, result, expires_at) "
                "VALUES (%s, %s, %s, %s, now() + (%s * interval '1 minute')) ON CONFLICT (cache_key) "
                "DO UPDATE SET result = EXCLUDED.result, expires_at = EXCLUDED.expires_at",
                (key, project_id, key, Jsonb(result), CACHE_TTL_MINUTES),
            )
        conn.commit()


def _cache_key(project_id: str, request: str) -> str:
    normalized = " ".join(request.lower().split())
    return hashlib.sha256(f"{project_id}:{normalized}".encode()).hexdigest()


def _get_cached(project_id: str, request: str) -> dict[str, Any] | None:
    key = _cache_key(project_id, request)
    with _connect() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT result FROM workflow_cache WHERE cache_key = %s AND project_id = %s AND expires_at > now()",
                (key, project_id),
            )
            row = cursor.fetchone()
    return row[0] if row else None


def _put_cached(project_id: str, request: str, result: dict[str, Any]) -> None:
    key = _cache_key(project_id, request)
    _store_cache_result(key, project_id, result)


def resolve_pending_report(user: User, *, project_id: str, session_id: uuid.UUID,
                           compress: bool) -> dict[str, Any]:
    project_id = project_id.upper()
    require_project_access(user, project_id)
    pending_key = _cache_key(project_id, f"pending:{user.id}:{session_id}")
    with _connect() as conn:
        with conn.cursor() as cursor:
            cursor.execute("SELECT result FROM workflow_cache WHERE cache_key = %s AND project_id = %s "
                           "AND expires_at > now()", (pending_key, project_id))
            row = cursor.fetchone()
            if not compress:
                cursor.execute("DELETE FROM workflow_cache WHERE cache_key = %s AND project_id = %s",
                               (pending_key, project_id))
        if not compress:
            conn.commit()
    if not compress:
        return {"status": "stopped", "message": "Report creation stopped; no report was created."}
    if row is None:
        return {"status": "no_pending_report", "message": "There is no pending oversized report to compress in this session."}
    pending = row[0]
    evidence = pending["evidence"]
    payload = json.dumps({"request": pending["request"], **evidence["content"],
                          "references": evidence["references"], "conflicts": evidence["conflicts"]},
                         ensure_ascii=False)
    if len(payload) > MAX_EVIDENCE_COMPRESSION_INPUT_CHARS:
        return {"status": "payload_too_large", "message":
                "The evidence is too large to compress safely in one request. Please narrow the report scope or stop."}
    from app.services.llm import get_llm_service

    compressed = get_llm_service().generate_structured(
        [{"role": "developer", "content": (
            "Compress the provided project evidence into a concise evidence-grounded weekly report. "
            "Preserve all material facts, uncertainty, missing-source statements, and conflicting claims; "
            "do not invent facts. Cite sources in the sources field.\n\n" +
            REPORT_PROMPT_PATH.read_text(encoding="utf-8"))},
         {"role": "user", "content": payload}], WeeklyReportDraft,
    )
    draft = compressed.output.model_dump()
    compact_payload = json.dumps({"request": pending["request"], **draft,
                                  "references": evidence["references"],
                                  "conflicts": evidence["conflicts"]}, ensure_ascii=False)
    if len(compact_payload) > MAX_REPORT_PAYLOAD_CHARS:
        return {"status": "payload_too_large", "message":
                "Evidence remains too large after compression. Please narrow the request or stop report creation."}
    report_id = report_service.create_report(
        user, project_id=project_id, title=pending["title"],
        content={"request": pending["request"], **draft,
                 "missing_evidence": evidence["content"].get("missing_evidence", []),
                 "uncertainty": evidence["content"].get("uncertainty"),
                 "evidence_compressed": True},
        references=evidence["references"], conflicts=evidence["conflicts"],
        complete=evidence["complete"], agent_name="Evidence Report Agent", session_id=session_id,
    )
    with _connect() as conn:
        with conn.cursor() as cursor:
            cursor.execute("DELETE FROM workflow_cache WHERE cache_key = %s AND project_id = %s",
                           (pending_key, project_id))
            cursor.execute("INSERT INTO model_usage (user_id, session_id, model, input_tokens, output_tokens, estimated_price) "
                           "VALUES (%s, %s, %s, %s, %s, %s)",
                           (user.id, session_id, compressed.usage.model, compressed.usage.input_tokens,
                            compressed.usage.output_tokens, compressed.usage.price))
        conn.commit()
    return {"status": "completed", "report_id": report_id,
            "message": "Evidence was compressed with citations retained."}


def _mcp_result(result: Any) -> Any:
    if result.isError:
        raise RuntimeError("Authorized MCP tool failed")
    for item in result.content:
        if getattr(item, "text", None):
            return json.loads(item.text)
    raise RuntimeError("Authorized MCP tool returned no structured result")


def _mcp_server_parameters() -> StdioServerParameters:
    inherited = {"PATH", "DATABASE_URL", "OPENAI_API_KEY", "OPENAI_MODEL", "EMBEDDING_MODEL_NAME",
                 "W06_RAG_FAILURE_MODE", "W06_MOCK_JIRA_FAILURE_MODE", "W06_APPROVAL_FAILURE_MODE"}
    environment = {key: value for key, value in os.environ.items() if key in inherited}
    return StdioServerParameters(command=sys.executable, args=["-m", "app.mcp.server"], env=environment)


async def _collect_evidence(user: User, project_id: str, session_id: uuid.UUID,
                            request: str, sprint_id: int | None) -> dict[str, Any]:
    references: list[dict[str, Any]] = []
    missing: list[str] = []
    conflicts: list[dict[str, Any]] = []
    jira_evidence: list[dict[str, Any]] = []
    summaries: list[str] = []
    input_tokens = output_tokens = 0
    estimated_price = 0.0
    deadline = time.monotonic() + EVIDENCE_TIMEOUT_SECONDS
    async with stdio_client(_mcp_server_parameters()) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            remaining = deadline - time.monotonic()
            try:
                raw = await asyncio.wait_for(session.call_tool(
                    "retrieve_project_documents", {"user_id": user.id, "project_id": project_id,
                                                    "session_id": str(session_id), "question": request}),
                    timeout=min(35, remaining))
                rag = _mcp_result(raw)
                if rag.get("answer"):
                    summaries.append(rag["answer"])
                input_tokens += rag.get("input_tokens", 0)
                output_tokens += rag.get("output_tokens", 0)
                estimated_price += rag.get("price", 0.0)
                citations = rag.get("citations", [])
                references.extend({"type": "document", **citation} for citation in citations)
                if not citations:
                    missing.append("documents: no matching evidence found")
            except Exception as exc:
                logger.warning("report generation document evidence unavailable (%s)", type(exc).__name__)
                missing.append("documents: unavailable")
            try:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Evidence collection deadline reached")
                raw = await asyncio.wait_for(session.call_tool(
                    "retrieve_jira_project", {"user_id": user.id, "project_id": project_id,
                                               "session_id": str(session_id)}), timeout=min(10, remaining))
                _mcp_result(raw)
                if sprint_id is None:
                    missing.append("Jira sprint: not specified")
                else:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError("Evidence collection deadline reached")
                    raw = await asyncio.wait_for(session.call_tool(
                        "retrieve_jira_sprint", {"user_id": user.id, "project_id": project_id,
                                                  "session_id": str(session_id), "sprint_id": sprint_id}),
                        timeout=min(10, remaining))
                    jira_evidence = _mcp_result(raw)
                    references.extend({"type": "jira", "issue_key": item["issue_key"],
                                       "project_id": item["project_id"]} for item in jira_evidence)
                    if not jira_evidence:
                        missing.append("Jira sprint: no issues found")
            except Exception as exc:
                logger.warning("report generation Jira evidence unavailable (%s)", type(exc).__name__)
                missing.append("Jira: unavailable")
    return {
        "content": {"document_summary": "\n\n".join(summaries) or None,
                    "jira_issues": jira_evidence, "missing_evidence": missing,
                    "uncertainty": "unknown" if missing else None},
        "references": references, "conflicts": conflicts,
        "complete": not missing and bool(references),
        "_usage": {"input_tokens": input_tokens, "output_tokens": output_tokens,
                   "estimated_price": estimated_price},
    }


async def generate_report(user: User, *, project_id: str, session_id: uuid.UUID, request: str,
                         title: str, sprint_id: int | None = None) -> dict[str, Any]:
    project_id = project_id.upper()
    require_project_access(user, project_id)
    from app.agent_logging import log_workflow_step

    log_workflow_step("report_generation", user_id=user.id, session_id=session_id, outcome="started")
    if len(request) > MAX_CONTEXT_CHARS:
        log_workflow_step("report_generation", user_id=user.id, session_id=session_id,
                          outcome="rejected_input_too_large")
        return {"status": "input_too_large",
                "message": f"This report request exceeds the {MAX_CONTEXT_CHARS:,}-character input limit. Please shorten it and try again."}
    cache_context = f"{request}\nsprint_id={sprint_id}"
    evidence = _get_cached(project_id, cache_context)
    log_workflow_step("report_evidence_cache", user_id=user.id, session_id=session_id,
                      outcome="hit" if evidence is not None else "miss")
    usage = None
    if evidence is None:
        evidence = await _collect_evidence(user, project_id, session_id, request, sprint_id)
        usage = evidence.pop("_usage", None)
        _put_cached(project_id, cache_context, evidence)
    payload = json.dumps({"request": request, **evidence["content"],
                          "references": evidence["references"], "conflicts": evidence["conflicts"]},
                         ensure_ascii=False)
    if len(payload) > MAX_REPORT_PAYLOAD_CHARS:
        pending_key = _cache_key(project_id, f"pending:{user.id}:{session_id}")
        _store_cache_result(pending_key, project_id, {
            "request": request, "title": title, "sprint_id": sprint_id, "evidence": evidence,
        })
        return {"status": "payload_too_large",
                "message": "The collected evidence exceeds the model payload limit. Would you like me to compress the evidence and retry, or stop report creation?"}
    from app.services.llm import get_llm_service

    try:
        draft_result = get_llm_service().generate_structured(
            [{"role": "developer", "content": REPORT_PROMPT_PATH.read_text(encoding="utf-8")},
             {"role": "user", "content": payload}],
            WeeklyReportDraft,
        )
    except Exception as exc:
        log_workflow_step("report_llm_draft", user_id=user.id, session_id=session_id,
                          outcome=f"failed_{type(exc).__name__}")
        message = str(exc).strip() or type(exc).__name__
        api_key = os.getenv("OPENAI_API_KEY")
        if api_key:
            message = message.replace(api_key, "[redacted]")
        message = re.sub(r"(?i)(bearer\s+)[A-Za-z0-9._~-]+", r"\1[redacted]", message)[:1000]
        return {"status": "model_error", "message": message}
    log_workflow_step("report_llm_draft", user_id=user.id, session_id=session_id, outcome="completed")
    draft = draft_result.output.model_dump()
    draft["document_summary"] = evidence["content"].get("document_summary")
    draft["jira_issues"] = evidence["content"].get("jira_issues", [])
    draft["missing_evidence"] = evidence["content"].get("missing_evidence", [])
    draft["uncertainty"] = evidence["content"].get("uncertainty")
    if usage is None:
        usage = {"input_tokens": 0, "output_tokens": 0, "estimated_price": 0.0}
    usage["input_tokens"] += draft_result.usage.input_tokens
    usage["output_tokens"] += draft_result.usage.output_tokens
    usage["estimated_price"] += draft_result.usage.price
    report_id = report_service.create_report(
        user, project_id=project_id, title=title,
        content={"request": request, **draft}, references=evidence["references"],
        conflicts=evidence["conflicts"], complete=evidence["complete"],
        agent_name="Evidence Report Agent", session_id=session_id,
    )
    if usage is not None:
        with _connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO model_usage (user_id, session_id, model, input_tokens, output_tokens, estimated_price) "
                    "VALUES (%s, %s, %s, %s, %s, %s)",
                    (user.id, session_id, draft_result.usage.model or os.getenv("OPENAI_MODEL", "gpt-6-luna"), usage["input_tokens"],
                     usage["output_tokens"], usage["estimated_price"]),
                )
            conn.commit()
    log_workflow_step("report_generation", user_id=user.id, session_id=session_id, outcome="completed")
    return {"status": "completed", "report_id": report_id}
