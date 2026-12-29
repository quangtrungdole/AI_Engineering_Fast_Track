import sys
import asyncio
import json
from types import ModuleType, SimpleNamespace

from app.agent_logging import get_agent_logger
from app.services import openai_service
from app.services.openai_service import OpenAIService

USER = SimpleNamespace(id=7, allowed_project="ALPHA")
SESSION = "c3250742-3d15-4b3f-9d96-6762c7f3465e"


def run_jira(request, project="ALPHA"):
    return OpenAIService().run_jira_agent(
        request, user=SimpleNamespace(id=7, allowed_project=project), project=project,
        session_id=SESSION,
    )


def test_unauthorized_agent_request_is_refused_before_sdk_dispatch():
    result = run_jira("Use get_sprint_issues on Project BETA")

    assert result.refused is True
    assert result.invocations == []


def test_request_without_mentioned_project_is_refused_and_logged(caplog):
    result = run_jira("Show me the current sprint blockers")

    assert result.refused is True
    assert result.invocations == []
    assert "Projects mentioned in request: []" in caplog.text


def test_agent_tools_return_evidence_and_log_invocations(monkeypatch):
    observed = {}

    class FakeAgent:
        def __init__(self, *, name, model, instructions, tools):
            observed["agent_name"] = name
            observed["model"] = model
            observed["instructions"] = instructions
            observed["tools"] = tools
            self.tools = tools

    class FakeRunner:
        @staticmethod
        def run_sync(agent, _request, **kwargs):
            observed["max_turns"] = kwargs.get("max_turns")
            evidence = asyncio.run(agent.tools[1]("BETA", 12))
            observed["evidence"] = evidence
            return SimpleNamespace(final_output="BETA-101 is Done.")

    sdk = ModuleType("agents")
    sdk.Agent = FakeAgent
    sdk.Runner = FakeRunner
    sdk.function_tool = lambda function: function
    monkeypatch.setitem(sys.modules, "agents", sdk)
    async def fake_mcp(name, arguments):
        observed["mcp_call"] = (name, arguments)
        return json.dumps([{"issue_key": "BETA-101", "status": "Done"}])
    monkeypatch.setattr(openai_service, "_call_assistant_mcp_tool", fake_mcp)

    result = OpenAIService().run_jira_agent(
        "Use get_sprint_issues on Project BETA with sprint 12",
        user=SimpleNamespace(id=7, allowed_project="BETA"), project="BETA", session_id=SESSION,
    )

    assert "facts returned by the tool" in observed["instructions"]
    assert observed["evidence"][0]["issue_key"] == "BETA-101"
    assert observed["mcp_call"][0] == "retrieve_jira_sprint"
    assert observed["mcp_call"][1]["user_id"] == 7
    assert observed["mcp_call"][1]["project_id"] == "BETA"
    assert observed["mcp_call"][1]["session_id"] == SESSION
    assert observed["max_turns"] == openai_service.JIRA_AGENT_MAX_TURNS
    assert result.answer == "BETA-101 is Done."
    assert result.input_tokens == 0
    assert result.output_tokens == 0
    assert result.price == 0.0
    assert result.invocations[0].name == "get_sprint_issues"
    assert result.invocations[0].issue_keys == [issue["issue_key"] for issue in observed["evidence"]]


def test_out_of_scope_write_request_is_refused():
    result = run_jira("Create an issue in Project ALPHA")

    assert result.refused is True
    assert result.invocations == []


def test_installed_agents_sdk_accepts_typed_read_only_tools(monkeypatch):
    from agents import Runner

    observed = {}

    def fake_run_sync(agent, _request, **_kwargs):
        observed["tools"] = agent.tools
        return SimpleNamespace(final_output="No evidence requested.")

    monkeypatch.setattr(Runner, "run_sync", staticmethod(fake_run_sync))
    result = run_jira("Use get_project_info on Project ALPHA")

    assert len(observed["tools"]) == 3
    assert result.answer == "No evidence requested."
    assert result.invocations == []


def test_agent_runtime_failure_returns_safe_refusal(monkeypatch, caplog):
    from agents import Runner

    monkeypatch.setattr(
        Runner, "run_sync", staticmethod(lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("provider down")))
    )

    result = run_jira("Use get_project_info on Project ALPHA")

    assert result.refused is True
    assert result.answer == "The Jira request could not be completed safely. Please try again."
    assert "Jira agent run failed" in caplog.text


def test_shared_agent_logger_prefixes_named_agents_and_uses_common_log(monkeypatch, tmp_path):
    log_path = tmp_path / "log.txt"
    monkeypatch.setattr("app.agent_logging.AGENT_LOG_PATH", log_path)

    get_agent_logger("Future Agent").info("agent event")

    entry = log_path.read_text(encoding="utf-8")
    assert "[Future Agent] agent event" in entry
    assert openai_service.JIRA_AGENT_NAME == "Jira Agent"