from types import SimpleNamespace
from unittest.mock import patch


def test_jira_agent_api_uses_deterministic_model(authenticated_client):
    result = SimpleNamespace(
        answer="The sprint has three open issues.",
        refused=False,
        invocations=[],
        input_tokens=12,
        output_tokens=7,
        price=0.00002,
    )
    with patch(
        "app.rag.get_llm_service",
        return_value=SimpleNamespace(run_jira_agent=lambda *_args, **_kwargs: result),
    ):
        response = authenticated_client.post(
            "/jira-agent",
            headers={"X-Allowed-Project": "ALPHA"},
            json={"request": "Summarize the current sprint."},
        )

    assert response.status_code == 200
    assert response.json()["answer"] == result.answer
    assert response.json()["tool_invocations"] == []
    assert response.json()["input_tokens"] == 12