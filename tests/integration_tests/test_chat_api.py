from types import SimpleNamespace
from unittest.mock import patch


def test_chat_session_turn_history_and_reset_use_deterministic_model(authenticated_client):
    from app.services.chat_service import IntentClassification

    model = SimpleNamespace(
        generate_structured=lambda *_args, **_kwargs: SimpleNamespace(
            output=IntentClassification(intent="normal_chat"),
            usage=SimpleNamespace(
                input_tokens=4,
                output_tokens=2,
                price=0.00001,
                model="gpt-6-luna",
            ),
        ),
        run_assistant_agent=lambda *_args, **_kwargs: SimpleNamespace(
            answer="Hello from the deterministic assistant.",
            model="gpt-6-luna",
            raw_result=SimpleNamespace(raw_responses=[]),
            tool_state={},
        ),
    )
    with patch("app.services.chat_service.get_llm_service", return_value=model):
        session = authenticated_client.get("/chat/session")
        assert session.status_code == 200
        session_id = session.json()["session_id"]
        turn = authenticated_client.post(
            "/chat/turn", json={"session_id": session_id, "message": "Hello"}
        )
        assert turn.status_code == 200
        assert turn.json()["response"] == "Hello from the deterministic assistant."
        history = authenticated_client.get(f"/chat/{session_id}")
        assert history.status_code == 200
        assert len(history.json()) == 1
        assert history.json()[0]["user_message"] == "Hello"
        reset = authenticated_client.delete(f"/chat/{session_id}")

    assert reset.status_code == 204
    assert authenticated_client.get(f"/chat/{session_id}").json() == []