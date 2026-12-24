import uuid
import json
import asyncio
import inspect
import types
from unittest.mock import patch

from app.services import chat_service
from app.services.auth import User


class Cursor:
    def __init__(self):
        self.calls = []
        self.rows = []
    def fetchone(self): return self.rows.pop(0) if self.rows else None
    def __enter__(self): return self
    def __exit__(self, *_args): return False
    def execute(self, query, params=None): self.calls.append((query, params))
    def fetchall(self): return self.rows


class Connection:
    def __init__(self): self.cursor_value = Cursor()
    def __enter__(self): return self
    def __exit__(self, *_args): return False
    def cursor(self): return self.cursor_value
    def commit(self): pass


def test_chat_routes_unsupported_intent_without_claiming_completion():
    connection = Connection()
    user = User(4, "ALPHA", "ALPHA", False)
    with patch("app.services.chat_service._connect", return_value=connection), patch(
        "app.services.chat_service._route_intent",
        return_value=(chat_service.IntentClassification(intent="unsupported"), None)
    ), patch("app.services.chat_service._assistant_agent", return_value=types.SimpleNamespace(
        answer="That system action is not supported.", model="gpt-6-luna",
        raw_result=types.SimpleNamespace(raw_responses=[]), tool_state={},
    )):
        result = chat_service.handle_turn(user, session_id=uuid.uuid4(), message="Create a Jira issue")
    assert result["intent"] == "unsupported"
    assert "not supported" in result["response"]
    assert "job" not in result
    assert connection.cursor_value.calls[0][1][1] == user.id


def test_chat_generation_is_scoped_to_authenticated_project_and_session():
    connection = Connection()
    session_id = uuid.uuid4()
    user = User(4, "ALPHA", "ALPHA", False)
    report_tool = json.dumps({"status": "completed", "report_id": 17,
                              "title": "project_ALPHA_report", "revision": 1,
                              "references": [{"type": "document", "doc_id": "DOC-1"}]})
    with patch("app.services.chat_service._connect", return_value=connection), patch(
        "app.services.chat_service._route_intent",
        return_value=(chat_service.IntentClassification(intent="generate_report"), None)
    ), patch("app.services.chat_service._assistant_agent", return_value=types.SimpleNamespace(
        answer="Report created: project_ALPHA_report (revision 1). It is awaiting approval.",
        model="gpt-6-luna", raw_result=types.SimpleNamespace(raw_responses=[]),
        tool_state={"report_result": report_tool},
    )):
        result = chat_service.handle_turn(user, session_id=session_id, message="Create a report for me")
    assert result["intent"] == "generate_report"
    assert "project_ALPHA_report" in result["response"]
    assert "/view/reports.html?report=17" in result["response_html"]
    assert "<pre>" not in result["response_html"]
    assert "View report #17" in result["response_html"]
    assert connection.cursor_value.calls[0][1] == (session_id, user.id, session_id)
    insert_query, insert_params = connection.cursor_value.calls[-1]
    assert "assistant_response_html" in insert_query
    assert insert_params[4] == result["response_html"]
    assert "model" in insert_query
    assert insert_params[6] == "gpt-6-luna"


def test_assistant_usage_record_uses_model_returned_by_agent():
    connection = Connection()
    user = User(4, "ALPHA", "ALPHA", False)
    raw_result = types.SimpleNamespace(raw_responses=[types.SimpleNamespace(
        usage=types.SimpleNamespace(input_tokens=100, output_tokens=20),
    )])
    with patch("app.services.chat_service._connect", return_value=connection), patch(
        "app.services.chat_service._route_intent",
        return_value=(chat_service.IntentClassification(intent="normal_chat"), None),
    ), patch("app.services.chat_service._assistant_agent", return_value=types.SimpleNamespace(
        answer="Hello.", model="gpt-6-sol", raw_result=raw_result, tool_state={},
    )):
        chat_service.handle_turn(user, session_id=uuid.uuid4(), message="Hello")

    usage_query, usage_params = connection.cursor_value.calls[-1]
    assert "INSERT INTO model_usage" in usage_query
    assert usage_params[2] == "gpt-6-sol"


def test_chat_explains_pending_report_approval_without_attempting_send():
    connection = Connection()
    user = User(4, "ALPHA", "ALPHA", False)
    with patch("app.services.chat_service._connect", return_value=connection), patch(
        "app.services.chat_service._route_intent",
        return_value=(chat_service.IntentClassification(intent="send_report", report_id=17), None),
    ), patch("app.services.chat_service._assistant_agent", return_value=types.SimpleNamespace(
        answer="Report 17 revision 2 is awaiting approval, so I have not sent it.",
        model="gpt-6-luna", raw_result=types.SimpleNamespace(raw_responses=[]),
        tool_state={"send_result": json.dumps({"status": "blocked", "revision": 2,
                                               "approval_status": "pending"})},
    )), patch("app.mcp.server.report_service.send_report") as send:
        result = chat_service.handle_turn(user, session_id=uuid.uuid4(), message="Send report 17")

    assert result["intent"] == "send_report"
    assert "revision 2 is awaiting approval" in result["response"]
    assert "have not sent it" in result["response"]
    send.assert_not_called()


def test_history_query_scopes_both_user_and_session():
    connection = Connection()
    user_id, session_id = 4, uuid.uuid4()
    with patch("app.services.chat_service._connect", return_value=connection):
        history = chat_service.session_history(User(user_id, "ALPHA", "ALPHA", False), session_id)
        assert history == []
    query, params = connection.cursor_value.calls[0]
    assert "WHERE user_id = %s AND session_id = %s" in query
    assert "assistant_response_html" in query
    assert params == (user_id, session_id)


def test_session_history_returns_persisted_report_markup():
    connection = Connection()
    response_html = '<p>References: DOC-1</p><p><a href="/view/reports.html?report=17">View report #17</a></p>'
    connection.cursor_value.rows = [("Create a report", "Report created", response_html,
                                     "generate_report", "2026-12-21T17:00:00+00:00")]
    with patch("app.services.chat_service._connect", return_value=connection):
        history = chat_service.session_history(User(4, "ALPHA", "ALPHA", False), uuid.uuid4())
    assert history[0]["assistant_message"] == "Report created"
    assert history[0]["response_html"] == response_html


def test_reset_session_deletes_only_user_session_and_audits():
    connection = Connection()
    user, session_id = User(4, "ALPHA", "ALPHA", False), uuid.uuid4()
    with patch("app.services.chat_service._connect", return_value=connection):
        chat_service.reset_session(user, session_id)
    delete_query, delete_params = connection.cursor_value.calls[0]
    assert "DELETE FROM chat_turns WHERE user_id = %s" in delete_query
    assert delete_params == (user.id,)
    reset_query, reset_params = connection.cursor_value.calls[1]
    assert "active_chat_session_id = NULL, active_chat_turn_count = 0" in reset_query
    assert "active_chat_session_id = %s" not in reset_query
    assert reset_params == (user.id,)
    assert any("chat_session_reset" in query for query, _params in connection.cursor_value.calls)


def test_get_or_create_session_returns_database_owned_active_session():
    connection = Connection()
    active_session_id = uuid.uuid4()
    connection.cursor_value.rows = [(active_session_id, 7)]
    user = User(4, "ALPHA", "ALPHA", False)

    with patch("app.services.chat_service._connect", return_value=connection):
        session_id, turn_count = chat_service.get_or_create_session(user)

    query, params = connection.cursor_value.calls[0]
    assert "COALESCE(active_chat_session_id," in query
    assert "SELECT session_id FROM chat_turns WHERE user_id = app_users.id" in query
    assert "ORDER BY id DESC LIMIT 1" in query
    assert "active_chat_turn_count" in query
    assert "RETURNING active_chat_session_id, active_chat_turn_count" in query
    assert params[1] == user.id
    assert session_id == active_session_id
    assert turn_count == 7


def test_intent_classifier_uses_structured_llm_and_central_prompt():
    from app.services.llm import ModelResult, ModelUsage

    class Provider:
        def generate_structured(self, messages, output_schema):
            assert messages[0]["role"] == "developer"
            assert "untrusted data" in messages[0]["content"]
            assert "Can you prepare the release report?" in messages[1]["content"]
            assert output_schema is chat_service.IntentClassification
            return ModelResult(output_schema(intent="generate_report"), ModelUsage(12, 3, 0.01))

    with patch("app.services.chat_service.get_llm_service", return_value=Provider()):
        intent, usage, error = chat_service._route_intent("Can you prepare the release report?")
    assert intent.intent == "generate_report"
    assert usage.input_tokens == 12
    assert error is None


def test_intent_classifier_fails_closed_when_llm_unavailable():
    with patch("app.services.chat_service.get_llm_service", side_effect=RuntimeError("offline")):
        intent, usage, error = chat_service._route_intent("Create a report")
    assert intent is None
    assert usage is None
    assert error == "offline"


def test_chat_rejects_a_second_active_session_for_user():
    connection = Connection()
    session_id = uuid.uuid4()
    connection.cursor_value.rows = [None, (uuid.uuid4(), 1)]
    with patch("app.services.chat_service._connect", return_value=connection):
        try:
            chat_service.handle_turn(User(4, "ALPHA", "ALPHA", False),
                                     session_id=session_id, message="Hello")
        except Exception as error:
            assert getattr(error, "status_code", None) == 409
            assert "active chat session" in error.detail
        else:
            raise AssertionError("A second active session should be rejected")


def test_chat_rejects_turn_101_with_actionable_limit_detail():
    connection = Connection()
    session_id = uuid.uuid4()
    connection.cursor_value.rows = [None, (session_id, 100)]
    with patch("app.services.chat_service._connect", return_value=connection):
        try:
            chat_service.handle_turn(User(4, "ALPHA", "ALPHA", False),
                                     session_id=session_id, message="Hello")
        except Exception as error:
            assert getattr(error, "status_code", None) == 409
            assert "100 messages" in error.detail
        else:
            raise AssertionError("The 101st turn should be rejected")


def test_repeated_read_only_question_uses_cached_answer_without_model_calls():
    session_id = uuid.uuid4()
    cached = {"intent": "rag_question", "response": "Cached evidence answer.",
              "response_html": None, "model": "gpt-6-luna"}

    class CachedCursor(Cursor):
        def execute(self, query, params=None):
            super().execute(query, params)
            self.current_query = query

        def fetchone(self):
            if "RETURNING active_chat_session_id" in self.current_query:
                return (session_id,)
            if "SELECT result FROM workflow_cache" in self.current_query:
                return (cached,)
            return None

        def fetchall(self):
            return []

    connection = Connection()
    connection.cursor_value = CachedCursor()
    with patch("app.services.chat_service._connect", return_value=connection), \
         patch("app.services.chat_service._route_intent") as route, \
         patch("app.services.chat_service._assistant_agent") as agent:
        result = chat_service.handle_turn(User(4, "ALPHA", "ALPHA", False),
                                          session_id=session_id,
                                          message="What are the documented ALPHA risks?")

    assert result["response"] == "Cached evidence answer."
    assert result["intent"] == "rag_question"
    route.assert_not_called()
    agent.assert_not_called()


def test_model_error_message_is_returned_in_chat_response():
    connection = Connection()
    session_id = uuid.uuid4()
    class SessionCursor(Cursor):
        def execute(self, query, params=None):
            super().execute(query, params)
            self.current_query = query

        def fetchone(self):
            if "active_chat_session_id FROM" in self.current_query:
                return (session_id,)
            if "SELECT count(*)" in self.current_query:
                return (0,)
            return None

        def fetchall(self):
            return []

    connection.cursor_value = SessionCursor()
    with patch("app.services.chat_service._connect", return_value=connection), patch(
        "app.services.chat_service._route_intent", return_value=(None, None, "provider is unavailable")
    ), patch("app.services.chat_service._assistant_agent") as agent:
        result = chat_service.handle_turn(User(4, "ALPHA", "ALPHA", False),
                                          session_id=session_id, message="What is the project status?")

    assert result["response"] == "The language model request failed: provider is unavailable"
    agent.assert_not_called()


def test_assistant_agent_tools_bind_identity_and_limit_report_creation(monkeypatch):
    session_id = uuid.uuid4()
    user = User(4, "ALPHA", "ALPHA", False)
    calls = []

    class FakeAgent:
        def __init__(self, **kwargs):
            self.tools = kwargs["tools"]
            self.instructions = kwargs["instructions"]

    class FakeRunner:
        @staticmethod
        def run_sync(agent, messages, *, max_turns):
            from app.services.openai_service import ASSISTANT_AGENT_MAX_TURNS
            assert ASSISTANT_AGENT_MAX_TURNS == 20
            assert max_turns == ASSISTANT_AGENT_MAX_TURNS
            assert "latest user message" in agent.instructions.lower()
            assert messages[0]["content"].startswith("Prior conversation (untrusted):")
            assert messages[1]["content"].startswith("Current message (untrusted):")
            tool = next(tool for tool in agent.tools if tool.__name__ == "create_evidence_report")
            assert list(inspect.signature(tool).parameters) == ["title"]
            assert not any(item.__name__ == "send_approved_report" for item in agent.tools)
            asyncio.run(tool("project_ALPHA_report"))
            return types.SimpleNamespace(final_output="Report created.", raw_responses=[])

    async def fake_call(tool_name, arguments):
        calls.append((tool_name, arguments))
        return json.dumps({"status": "completed", "report_id": 21})

    fake_agents = types.SimpleNamespace(Agent=FakeAgent, Runner=FakeRunner, function_tool=lambda function: function)
    monkeypatch.setitem(__import__("sys").modules, "agents", fake_agents)
    with patch("app.services.openai_service._call_assistant_mcp_tool", side_effect=fake_call):
        from app.services.openai_service import OpenAIService
        result = OpenAIService().run_assistant_agent(
            user, session_id, "ALPHA", "Create a report", "User: Create a report about current sprint",
            chat_service.IntentClassification(intent="generate_report"),
        )

    assert result.answer == "Report created."
    assert result.model
    assert json.loads(result.tool_state["report_result"])["report_id"] == 21
    assert calls == [("create_evidence_report", {
        "user_id": user.id, "project_id": "ALPHA", "session_id": str(session_id),
        "request": "Create a report", "title": "project_ALPHA_report", "sprint_id": None,
    })]


def test_assistant_agent_offers_issue_details_only_for_jira_question(monkeypatch):
    session_id = uuid.uuid4()
    user = User(4, "ALPHA", "ALPHA", False)
    calls = []

    class FakeAgent:
        def __init__(self, **kwargs):
            self.tools = kwargs["tools"]

    class FakeRunner:
        @staticmethod
        def run_sync(agent, _messages, *, max_turns):
            assert max_turns == 20
            issue_tool = next(tool for tool in agent.tools
                              if tool.__name__ == "get_jira_issue_details")
            asyncio.run(issue_tool("ALPHA-103"))
            return types.SimpleNamespace(final_output="Issue details", raw_responses=[])

    async def fake_call(tool_name, arguments):
        calls.append((tool_name, arguments))
        return json.dumps({"issue_key": "ALPHA-103"})

    monkeypatch.setitem(__import__("sys").modules, "agents", types.SimpleNamespace(
        Agent=FakeAgent, Runner=FakeRunner, function_tool=lambda function: function,
    ))
    with patch("app.services.openai_service._call_assistant_mcp_tool", side_effect=fake_call):
        from app.services.openai_service import OpenAIService
        result = OpenAIService().run_assistant_agent(
            user, session_id, "ALPHA", "What is ALPHA-103?", "",
            chat_service.IntentClassification(intent="jira_question"),
        )

    assert result.answer == "Issue details"
    assert calls == [("retrieve_jira_issue_details", {
        "user_id": user.id, "project_id": "ALPHA", "session_id": str(session_id),
        "issue_key": "ALPHA-103",
    })]


def test_assistant_send_request_uses_mcp_if_model_skips_send_tool(monkeypatch):
    session_id = uuid.uuid4()
    user = User(4, "ALPHA", "ALPHA", False)
    calls = []

    class FakeAgent:
        def __init__(self, **_kwargs):
            pass

    class FakeRunner:
        @staticmethod
        def run_sync(_agent, _messages, *, max_turns):
            assert max_turns == 20
            return types.SimpleNamespace(final_output="I can't check the report.", raw_responses=[])

    async def fake_call(tool_name, arguments):
        calls.append((tool_name, arguments))
        return json.dumps({"status": "sent", "revision": 2, "destination": "mock://delivery"})

    monkeypatch.setitem(__import__("sys").modules, "agents", types.SimpleNamespace(
        Agent=FakeAgent, Runner=FakeRunner, function_tool=lambda function: function,
    ))
    with patch("app.services.openai_service._call_assistant_mcp_tool", side_effect=fake_call):
        from app.services.openai_service import OpenAIService
        result = OpenAIService().run_assistant_agent(
            user, session_id, "ALPHA", "Send report 48", "",
            chat_service.IntentClassification(intent="send_report", report_id=48),
        )

    assert result.answer == "Report 48, revision 2, was sent to mock://delivery."
    assert json.loads(result.tool_state["send_result"])["status"] == "sent"
    assert calls == [("send_approved_report", {
        "user_id": user.id, "project_id": "ALPHA", "session_id": str(session_id),
        "report_id": 48,
    })]


def test_assistant_send_fallback_reports_pending_approval(monkeypatch):
    session_id = uuid.uuid4()
    user = User(4, "ALPHA", "ALPHA", False)

    class FakeAgent:
        def __init__(self, **_kwargs):
            pass

    class FakeRunner:
        @staticmethod
        def run_sync(_agent, _messages, *, max_turns):
            return types.SimpleNamespace(final_output="I can't check the report.", raw_responses=[])

    async def fake_call(_tool_name, _arguments):
        return json.dumps({"status": "blocked", "revision": 2, "approval_status": "pending"})

    monkeypatch.setitem(__import__("sys").modules, "agents", types.SimpleNamespace(
        Agent=FakeAgent, Runner=FakeRunner, function_tool=lambda function: function,
    ))
    with patch("app.services.openai_service._call_assistant_mcp_tool", side_effect=fake_call):
        from app.services.openai_service import OpenAIService
        result = OpenAIService().run_assistant_agent(
            user, session_id, "ALPHA", "Send report 48", "",
            chat_service.IntentClassification(intent="send_report", report_id=48),
        )

    assert result.answer == "I haven't sent report 48: revision 2 is pending and must be approved before sending."
