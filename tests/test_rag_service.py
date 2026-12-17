from unittest.mock import Mock, patch

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.schemas import GroundedAnswer, RAGRequest
from app.services.llm import ModelResult, ModelUsage
from app.services.rag_service import ProjectAccessDenied, answer_question
from app.services.vector_store import SearchResult

client = TestClient(app)


def search_result(doc_id: str, text: str, project: str = "ALPHA") -> SearchResult:
    return SearchResult(
        text=text,
        doc_id=doc_id,
        project_id=project,
        source_path=f"{doc_id}.md",
        chunk_index=0,
        start_token=0,
        end_token=10,
        distance=0.1,
    )


def test_denial_happens_before_retrieval_or_generation():
    with patch("app.services.rag_service.search") as retrieve, patch(
        "app.services.rag_service.get_llm_service"
    ) as provider:
        with pytest.raises(ProjectAccessDenied):
            answer_question(RAGRequest(project_id="ALPHA", question="Q"), "BETA")

    retrieve.assert_not_called()
    provider.assert_not_called()


def test_answer_uses_only_authorized_evidence_and_returns_citations():
    evidence = [
        search_result("doc-a", "Alpha project deadline is June."),
        search_result("doc-b", "Alpha project was extended to July."),
        search_result("foreign", "Private beta details.", "BETA"),
    ]
    provider = Mock()
    provider.generate_structured.return_value = ModelResult(
        GroundedAnswer(answer="The sources disagree: June versus July."),
        ModelUsage(120, 24, 0.000024),
    )
    request = RAGRequest(project_id="ALPHA", question="When is the deadline?")
    with patch("app.services.rag_service.search", return_value=evidence), patch(
        "app.services.rag_service.get_llm_service", return_value=provider
    ):
        response = answer_question(request, "ALPHA")

    assert [citation.doc_id for citation in response.citations] == ["doc-a", "doc-b"]
    assert [citation.project_id for citation in response.citations] == ["ALPHA", "ALPHA"]
    assert response.citations[0].text == "Alpha project deadline is June."
    assert "Private beta details" not in provider.generate_structured.call_args.args[0][0]["content"]
    assert "June" in provider.generate_structured.call_args.args[0][0]["content"]
    assert response.answer and "disagree" in response.answer
    assert (response.input_tokens, response.output_tokens, response.price) == (120, 24, 0.000024)
    assert provider.generate_structured.call_args.args[1] is GroundedAnswer


def test_empty_retrieval_abstains_without_calling_model():
    provider = Mock()
    with patch("app.services.rag_service.search", return_value=[]), patch(
        "app.services.rag_service.get_llm_service", return_value=provider
    ):
        response = answer_question(
            RAGRequest(project_id="ALPHA", question="Unknown?"), "ALPHA"
        )

    assert response.answer is None
    assert response.citations == []
    assert response.price == 0
    provider.generate_structured.assert_not_called()


def test_rag_route_denies_missing_or_wrong_project_header():
    response = client.post("/rag", json={"project_id": "ALPHA", "question": "Q"})
    assert response.status_code == 403