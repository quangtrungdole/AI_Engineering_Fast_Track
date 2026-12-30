from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.main import app
from app.mock_jira import app as mock_jira_app
from app.services.auth import User, get_current_user

client = TestClient(app)
mock_jira_client = TestClient(mock_jira_app)


def test_search_is_served_by_main_app(monkeypatch):
    monkeypatch.setattr("app.rag.search", lambda query, project_id, top_k: [])
    monkeypatch.setitem(
        app.dependency_overrides,
        get_current_user,
        lambda: User(id=1, username="ALPHA", allowed_project="ALPHA", is_admin=False),
    )

    response = client.post(
        "/search",
        headers={"X-Allowed-Project": "BETA"},
        json={"query": "release date", "project_id": "ALPHA"},
    )

    assert response.status_code == 200
    assert response.json() == []


def test_search_rejects_cross_project_request_despite_forged_header(monkeypatch):
    monkeypatch.setitem(
        app.dependency_overrides,
        get_current_user,
        lambda: User(id=1, username="ALPHA", allowed_project="ALPHA", is_admin=False),
    )
    response = client.post(
        "/search",
        headers={"X-Allowed-Project": "BETA"},
        json={"query": "release date", "project_id": "BETA"},
    )

    assert response.status_code == 403


def test_rag_internal_failure_logs_only_exception_type(monkeypatch, caplog):
    monkeypatch.setitem(
        app.dependency_overrides,
        get_current_user,
        lambda: User(id=1, username="ALPHA", allowed_project="ALPHA", is_admin=False),
    )
    monkeypatch.setattr(
        "app.rag.answer_question",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("sensitive detail")),
    )

    response = client.post(
        "/rag",
        json={"project_id": "ALPHA", "question": "test question"},
    )

    assert response.status_code == 500
    assert response.json() == {"detail": "RAG request failed"}
    assert "type=RuntimeError" in caplog.text
    assert "sensitive detail" not in caplog.text


def test_search_is_not_served_by_mock_jira():
    response = mock_jira_client.post(
        "/search",
        headers={"X-Allowed-Project": "ALPHA"},
        json={"query": "release date", "project_id": "ALPHA"},
    )

    assert response.status_code == 404


def test_jira_agent_api_returns_answer_audit_and_usage(monkeypatch):
    invocation = SimpleNamespace(model_dump=lambda: {"name": "get_project_info", "arguments": {"project_key": "ALPHA"}, "issue_keys": []})
    result = SimpleNamespace(answer="ALPHA has records", refused=False, invocations=[invocation],
                             input_tokens=12, output_tokens=5, price=0.0000037)
    monkeypatch.setattr("app.rag.get_llm_service", lambda: SimpleNamespace(
        run_jira_agent=lambda request, *, user, project, session_id: result
    ))
    app.dependency_overrides[get_current_user] = lambda: User(
        id=7, username="alpha", allowed_project="ALPHA", is_admin=False,
    )

    response = client.post("/jira-agent", headers={"X-Allowed-Project": "ALPHA", "Authorization": "Bearer test"},
                           json={"request": "Project ALPHA information"})
    app.dependency_overrides.pop(get_current_user, None)

    assert response.status_code == 200
    assert response.json()["answer"] == "ALPHA has records"
    assert response.json()["input_tokens"] == 12
    assert response.json()["output_tokens"] == 5
    assert response.json()["price"] == 0.0000037
    assert response.json()["tool_invocations"][0]["name"] == "get_project_info"


def test_jira_agent_api_requires_bearer_authentication():
    response = client.post("/jira-agent", json={"request": "Project ALPHA information"})

    assert response.status_code == 401