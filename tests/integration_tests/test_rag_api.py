from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.schemas import GroundedAnswer


def test_real_pgvector_search_and_api_rag_with_deterministic_model(indexed_document):
    with TestClient(app) as client:
        search = client.post(
            "/search",
            headers={"X-Allowed-Project": "ALPHA"},
            json={"query": "When is the Alpha review?", "project_id": "ALPHA", "top_k": 5},
        )
        assert search.status_code == 200
        assert any(item["doc_id"] == indexed_document.doc_id for item in search.json())

        model_result = SimpleNamespace(
            output=GroundedAnswer(answer="The review is Thursday morning."),
            usage=SimpleNamespace(input_tokens=20, output_tokens=8, price=0.00001),
        )
        with patch(
            "app.services.rag_service.get_llm_service",
            return_value=SimpleNamespace(
                generate_structured=lambda *_args, **_kwargs: model_result
            ),
        ):
            response = client.post(
                "/rag",
                headers={"X-Allowed-Project": "ALPHA"},
                json={
                    "project_id": "ALPHA",
                    "question": "When is the Alpha review?",
                    "top_k": 5,
                },
            )

    assert response.status_code == 200
    body = response.json()
    assert body["answer"] == "The review is Thursday morning."
    assert any(item["doc_id"] == indexed_document.doc_id for item in body["citations"])
    assert body["input_tokens"] == 20