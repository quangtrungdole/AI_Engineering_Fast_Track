"""Provider-neutral language model contracts and provider selection."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Generic, TypeVar

T = TypeVar("T")


@dataclass(frozen=True)
class ModelUsage:
    input_tokens: int
    output_tokens: int
    price: float
    model: str | None = None


@dataclass(frozen=True)
class ModelResult(Generic[T]):
    output: T
    usage: ModelUsage


@dataclass(frozen=True)
class JiraAgentResult:
    answer: str
    invocations: list[Any]
    refused: bool = False
    input_tokens: int = 0
    output_tokens: int = 0
    price: float = 0.0


@dataclass(frozen=True)
class AssistantAgentResult:
    answer: str
    model: str
    raw_result: Any
    tool_state: dict[str, Any]


class LLMService(ABC):
    """Common interface implemented by model providers."""

    @abstractmethod
    def generate_structured(
        self, messages: list[dict[str, str]], output_schema: type[T], *, model: str | None = None
    ) -> ModelResult[T]:
        """Generate a schema-constrained result and report token usage/cost."""

    @abstractmethod
    def analyze_meeting(self, meeting_text: str) -> ModelResult[Any]:
        """Run the application's structured meeting-analysis task."""

    @abstractmethod
    def run_jira_agent(self, request: str, *, user: Any, project: str,
                       session_id: Any) -> JiraAgentResult:
        """Run a read-only Jira agent within the caller's project authorization."""

    @abstractmethod
    def run_assistant_agent(
        self, user: Any, session_id: Any, project: str, message: str, context: str,
        classification: Any,
    ) -> AssistantAgentResult:
        """Run bounded overall chat orchestration with caller-bound MCP tools."""


class LLMServiceUnavailableError(RuntimeError):
    """No configured language-model provider could be created."""


def get_llm_service() -> LLMService:
    """Return the configured model provider (OpenAI by default)."""
    try:
        from app.services.openai_service import OpenAIService

        service = OpenAIService()
    except (ImportError, RuntimeError) as exc:
        raise LLMServiceUnavailableError("No language-model service is available") from exc
    if not isinstance(service, LLMService):
        raise LLMServiceUnavailableError("No language-model service is available")
    return service