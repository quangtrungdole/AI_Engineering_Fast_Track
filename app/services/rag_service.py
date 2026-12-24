"""Evidence-grounded, project-authorized retrieval-augmented answers."""

from pathlib import Path
import os

from app.schemas import Citation, GroundedAnswer, RAGRequest, RAGResponse
from app.services.llm import get_llm_service
from app.services.openai_service import ModelResponseError
from app.services.vector_store import search

RAG_PROMPT_PATH = Path(__file__).parents[1] / "prompts" / "rag_question_answering.md"


class ProjectAccessDenied(Exception):
    """The caller is not authorized for the requested project."""


def answer_question(request: RAGRequest, allowed_project: str | None) -> RAGResponse:
    if allowed_project != request.project_id.upper():
        raise ProjectAccessDenied("Training access denied")
    if os.getenv("W06_RAG_FAILURE_MODE") == "outage":
        raise ConnectionError("Injected RAG outage")

    results = [
        result
        for result in search(request.question, request.project_id, top_k=request.top_k)
        if result.project_id.upper() == request.project_id.upper()
    ]
    citations = [
        Citation(
            doc_id=result.doc_id,
            project_id=result.project_id,
            source_path=result.source_path,
            text=result.text,
            chunk_index=result.chunk_index,
        )
        for result in results
    ]
    if not results:
        return RAGResponse(
            answer=None, citations=[], input_tokens=0, output_tokens=0, price=0.0
        )

    evidence = "\n\n".join(
        f"[Document {result.doc_id}, chunk {result.chunk_index}]\n{result.text}"
        for result in results
    )
    prompt = RAG_PROMPT_PATH.read_text(encoding="utf-8").format(
        question=request.question,
        evidence=evidence,
    )
    result = get_llm_service().generate_structured(
        [{"role": "user", "content": prompt}], GroundedAnswer
    )
    if result.output.answer is not None and not result.output.answer.strip():
        raise ModelResponseError("Model returned an empty answer instead of abstaining")
    return RAGResponse(
        answer=result.output.answer,
        citations=citations,
        input_tokens=result.usage.input_tokens,
        output_tokens=result.usage.output_tokens,
        price=result.usage.price,
    )