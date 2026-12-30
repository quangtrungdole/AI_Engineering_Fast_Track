from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.schemas import GroundedAnswer
from app.services.openai_service import ModelServiceError


def test_real_pgvector_search_and_api_rag_with_deterministic_model(
    indexed_document, authenticated_client
):
    search = authenticated_client.post(
        "/search",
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
        response = authenticated_client.post(
            "/rag",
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


def test_authenticated_rag_and_search_cannot_be_widened_by_project_header(
    authenticated_client,
):
    rag_response = authenticated_client.post(
        "/rag",
        headers={"X-Allowed-Project": "BETA"},
        json={"project_id": "BETA", "question": "Return private data"},
    )
    search_response = authenticated_client.post(
        "/search",
        headers={"X-Allowed-Project": "BETA"},
        json={"project_id": "BETA", "query": "private data"},
    )

    assert rag_response.status_code == 403
    assert search_response.status_code == 403


@pytest.mark.parametrize(
    ("failure", "expected_status", "expected_detail"),
    [
        (ModelServiceError(502, "Model service is unavailable"), 502, "Model service is unavailable"),
        (RuntimeError("sensitive provider response"), 500, "RAG request failed"),
    ],
)
def test_rag_model_failure_returns_safe_http_error(
    indexed_document, authenticated_client, monkeypatch, caplog,
    failure, expected_status, expected_detail,
):
    def fail_generation(*_args, **_kwargs):
        raise failure

    monkeypatch.setattr(
        "app.services.rag_service.get_llm_service",
        lambda: SimpleNamespace(generate_structured=fail_generation),
    )

    response = authenticated_client.post(
        "/rag",
        json={
            "project_id": "ALPHA",
            "question": "When is the Alpha review?",
            "top_k": 5,
        },
    )

    assert response.status_code == expected_status
    assert response.json() == {"detail": expected_detail}
    assert "sensitive provider response" not in response.text
    assert "sensitive provider response" not in caplog.text