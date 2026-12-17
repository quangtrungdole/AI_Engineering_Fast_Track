"""Service helpers for calling the OpenAI Responses API.

Configuration is loaded from environment variables, preferably from a local
``.env`` file during development. Never commit the real API key.
"""

from __future__ import annotations

import os
import logging
import time
from pathlib import Path
from typing import Any, Callable, Literal, TypedDict

from dotenv import load_dotenv
from openai import APIConnectionError, APITimeoutError, APIStatusError, OpenAI, RateLimitError

from app.agent_logging import get_agent_logger
from app.schemas import MeetingAnalysis
from app.services.llm import JiraAgentResult, LLMService, ModelResult, ModelUsage

load_dotenv()

DEFAULT_MODEL = "gpt-6-luna"
MODEL_PRICING_PER_MILLION_TOKENS = {
    "gpt-5.6-luna": (0.20, 1.20),
    "gpt-6-luna": (0.10, 0.50),
    "gpt-6-sol": (2.00, 10.00),
    "gpt-6-astra": (10.00, 50.00),
}
SUPPORTED_FILE_EXTENSIONS = {".md", ".txt"}
MEETING_PROMPT_PATH = Path(__file__).parents[1] / "prompts" / "meeting_analysis.md"
MAX_ATTEMPTS = 3
JIRA_AGENT_NAME = "Jira Agent"
JIRA_AGENT_PROMPT_PATH = Path(__file__).parents[1] / "prompts" / "jira_agent.md"
JIRA_AGENT_MAX_TURNS = 6


class Message(TypedDict):
    role: Literal["developer", "system", "user", "assistant"]
    content: str


class ModelServiceError(RuntimeError):
    """An upstream model failure safe to expose as an HTTP error."""

    def __init__(self, status_code: int, public_message: str) -> None:
        super().__init__(public_message)
        self.status_code = status_code
        self.public_message = public_message


class ModelResponseError(RuntimeError):
    """The upstream request succeeded but did not satisfy the output schema."""


def _usage(response: object, model: str) -> ModelUsage:
    usage = getattr(response, "usage", None)
    if usage is None:
        raise ModelResponseError("Model response did not include token usage")
    try:
        input_tokens = int(usage.input_tokens)
        output_tokens = int(usage.output_tokens)
        input_rate, output_rate = MODEL_PRICING_PER_MILLION_TOKENS[model]
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise ModelResponseError("Model usage or pricing information is unavailable") from exc
    price = (input_tokens * input_rate + output_tokens * output_rate) / 1_000_000
    return ModelUsage(input_tokens, output_tokens, price)


class OpenAIService(LLMService):
    """OpenAI implementation of the shared LLM contract."""

    def generate_structured(
        self,
        messages: list[dict[str, str]],
        output_schema: type,
        *,
        model: str | None = None,
    ) -> ModelResult:
        if not messages:
            raise ValueError("messages must contain at least one message")
        selected_model = _selected_model(model)
        response = _client().responses.parse(
            model=selected_model,
            input=messages,
            text_format=output_schema,
        )
        parsed = response.output_parsed
        if not isinstance(parsed, output_schema):
            raise ModelResponseError("Structured output was missing or invalid")
        return ModelResult(parsed, _usage(response, selected_model))

    def analyze_meeting(self, meeting_text: str) -> ModelResult[MeetingAnalysis]:
        return _analyze_meeting(meeting_text)

    def run_jira_agent(self, request: str, *, allowed_project: str) -> JiraAgentResult:
        """Run the Agents SDK with only the three local, read-only Jira tools."""
        return _run_jira_agent(request, allowed_project=allowed_project)

def _client() -> OpenAI:
    """Create an authenticated OpenAI client from the environment."""
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError(
            "OPENAI_API_KEY is not set. Add it to .env or the process environment."
        )
    # Retry policy is implemented below so Retry-After can be honored consistently.
    return OpenAI(api_key=api_key, max_retries=0)


def _selected_model(model: str | None) -> str:
    selected_model = model or os.getenv("OPENAI_MODEL", DEFAULT_MODEL)
    return selected_model


def generate_from_messages(
    messages: list[Message],
    *,
    model: str | None = None,
) -> str:
    """Generate a response from messages containing ``role`` and ``content``."""
    if not messages:
        raise ValueError("messages must contain at least one message")

    selected_model = _selected_model(model)
    response = _client().responses.create(
        model=selected_model,
        input=messages,
    )
    return response.output_text


def generate_from_text(
    text: str,
    *,
    model: str | None = None,
) -> str:
    """Generate a response from one user text prompt."""
    if not text.strip():
        raise ValueError("text must not be empty")
    return generate_from_messages(
        [{"role": "user", "content": text}],
        model=model,
    )


def generate_from_file(
    file_path: str | Path,
    *,
    model: str | None = None,
) -> str:
    """Read a UTF-8 ``.md`` or ``.txt`` file and generate a response."""
    path = Path(file_path)
    if path.suffix.lower() not in SUPPORTED_FILE_EXTENSIONS:
        raise ValueError("file_path must point to a .md or .txt file")
    return generate_from_text(
        path.read_text(encoding="utf-8"),
        model=model,
    )


def _meeting_prompt() -> str:
    return MEETING_PROMPT_PATH.read_text(encoding="utf-8")


def _retry_after_seconds(error: BaseException, attempt: int) -> float:
    response = getattr(error, "response", None)
    headers = getattr(response, "headers", None)
    retry_after = headers.get("retry-after") if headers else None
    try:
        if retry_after is not None:
            return max(0.0, float(retry_after))
    except ValueError:
        pass
    return float(2 ** (attempt - 1))


def _analyze_meeting(
    meeting_text: str,
    *,
    model: str | None = None,
    reasoning: str = "none",
    sleep: Callable[[float], None] = time.sleep,
) -> ModelResult[MeetingAnalysis]:
    """Extract structured meeting facts, retrying transient upstream failures."""
    if not meeting_text.strip():
        raise ValueError("meeting_text must not be empty")

    client = _client()
    selected_model = _selected_model(model)
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            response = client.responses.parse(
                model=selected_model,
                input=[
                    {"role": "developer", "content": _meeting_prompt()},
                    {"role": "user", "content": meeting_text},
                ],
                text_format=MeetingAnalysis,
                reasoning={"effort": reasoning},
            )
            parsed = response.output_parsed
            if not isinstance(parsed, MeetingAnalysis):
                raise ModelResponseError("Structured output was missing or invalid")
            return ModelResult(parsed, _usage(response, selected_model))
        except (APITimeoutError, APIConnectionError, RateLimitError) as exc:
            if attempt == MAX_ATTEMPTS:
                if isinstance(exc, RateLimitError):
                    raise ModelServiceError(429, "Model rate limit exceeded; retry later") from exc
                raise ModelServiceError(504, "Model request timed out") from exc
            sleep(_retry_after_seconds(exc, attempt))
        except APIStatusError as exc:
            status = getattr(exc, "status_code", 502)
            if status >= 500 and attempt < MAX_ATTEMPTS:
                sleep(_retry_after_seconds(exc, attempt))
                continue
            if status >= 500:
                raise ModelServiceError(502, "Model service is unavailable") from exc
            raise ModelServiceError(502, "Model request failed") from exc

def _run_jira_agent(request: str, *, allowed_project: str) -> JiraAgentResult:
    """Run the Agents SDK with only the three local, read-only Jira tools."""
    import re

    from app.mock_jira import PROJECTS

    logger = get_agent_logger(JIRA_AGENT_NAME)
    logger.info("Orchestration started; allowed_project=%s request=%s", allowed_project, request)

    mentioned_projects = set(re.findall(r"\b([A-Z]+)(?:-\d+)?\b", request)) & PROJECTS
    logger.info("Projects mentioned in request: %s", sorted(mentioned_projects))
    if not mentioned_projects:
        logger.info("Request refused because no project was mentioned")
        return JiraAgentResult("Request refused: please specify an Jira project.", [], True)
    if allowed_project not in PROJECTS or mentioned_projects != {allowed_project}:
        logger.info("Request refused during authorization")
        return JiraAgentResult("Request refused: the requested project is not authorized.", [], True)
    if re.search(r"\b(create|update|delete|send|modify|write)\b", request, re.IGNORECASE):
        logger.info("Request refused by read-only policy")
        return JiraAgentResult("Request refused: only read-only Jira requests are supported.", [], True)

    from agents import Agent, Runner, function_tool
    from fastapi import HTTPException

    from app.tools.jira_tools import JiraTools

    tools = JiraTools(allowed_project)

    @function_tool
    def get_project_info(project_key: str) -> dict[str, Any]:
        """Return information about an authorized Jira project."""
        return _invoke_tool(logger, tools, "get_project_info", {"project_key": project_key})

    @function_tool
    def get_sprint_issues(project_key: str, sprint_id: int) -> list[dict[str, Any]]:
        """Return all matching sprint issues from the unpaginated mock Jira fixture."""
        return _invoke_tool(
            logger, tools, "get_sprint_issues",
            {"project_key": project_key, "sprint_id": sprint_id},
        )

    @function_tool
    def get_issue_details(issue_key: str) -> dict[str, Any]:
        """Return one authorized Jira issue with Python-derived flags."""
        return _invoke_tool(logger, tools, "get_issue_details", {"issue_key": issue_key})

    agent = Agent(
        name=JIRA_AGENT_NAME,
        model=_selected_model(None),
        instructions=JIRA_AGENT_PROMPT_PATH.read_text(encoding="utf-8"),
        tools=[get_project_info, get_sprint_issues, get_issue_details],
    )
    try:
        logger.info("Agent orchestration dispatched")
        result = Runner.run_sync(agent, request, max_turns=JIRA_AGENT_MAX_TURNS)
    except HTTPException as exc:
        if exc.status_code in (403, 404, 413):
            logger.info("Agent handoff refused: status=%s", exc.status_code)
            return JiraAgentResult("Request refused: the requested Jira resource is unavailable.", [], True)
        logger.exception("Unexpected HTTP error during Jira agent handoff")
        return JiraAgentResult("The Jira request could not be completed safely. Please try again.", [], True)
    except Exception:
        logger.exception("Jira agent run failed")
        return JiraAgentResult("The Jira request could not be completed safely. Please try again.", [], True)
    input_tokens, output_tokens, price = _agent_usage(result, _selected_model(None))
    answer = str(result.final_output)
    logger.info("Agent completed; invocations=%s result=%s", [item.model_dump() for item in tools.invocations], answer)
    return JiraAgentResult(answer, list(tools.invocations), False, input_tokens, output_tokens, price)

def _invoke_tool(logger: logging.Logger, tools: Any, name: str,
                 arguments: dict[str, Any]) -> Any:
    logger.info("Handoff started; tool=%s args=%s", name, arguments)
    output = getattr(tools, name)(**arguments)
    logger.info("Handoff completed; tool=%s", name)
    return output

def _agent_usage(result: Any, model: str) -> tuple[int, int, float]:
    input_tokens = output_tokens = 0
    for response in getattr(result, "raw_responses", []):
        usage = getattr(response, "usage", None)
        if usage is not None:
            input_tokens += int(getattr(usage, "input_tokens", 0) or 0)
            output_tokens += int(getattr(usage, "output_tokens", 0) or 0)
    try:
        input_rate, output_rate = MODEL_PRICING_PER_MILLION_TOKENS[model]
    except KeyError as exc:
        raise ModelResponseError("Model pricing information is unavailable") from exc
    price = (input_tokens * input_rate + output_tokens * output_rate) / 1_000_000
    return input_tokens, output_tokens, price