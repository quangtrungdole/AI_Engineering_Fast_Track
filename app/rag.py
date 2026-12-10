"""Project-scoped search and evidence-grounded RAG routes."""
from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from app.schemas import RAGRequest, RAGResponse
from app.services.openai_service import ModelResponseError, ModelServiceError
from app.services.rag_service import ProjectAccessDenied, answer_question
from app.services.vector_store import SearchResult, search

router = APIRouter()

class SearchRequest(BaseModel):
    """Input for the Week 3 project-scoped document search endpoint."""
    query: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    top_k: int = Field(default=5, ge=1, le=50)


@router.post("/rag", response_model=RAGResponse)
def rag_question(
    request: RAGRequest, x_allowed_project: str | None = Header(default=None)
) -> RAGResponse:
    try:
        return answer_question(request, x_allowed_project)
    except ProjectAccessDenied as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ModelResponseError as exc:
        raise HTTPException(status_code=502, detail="Model returned an invalid response") from exc
    except ModelServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.public_message) from exc

@router.post("/search", response_model=list[SearchResult])
def search_documents(
    request: SearchRequest, x_allowed_project: str | None = Header(default=None)
) -> list[SearchResult]:
    """Search chunks only after confirming access to the requested project."""
    if x_allowed_project != request.project_id.upper():
        raise HTTPException(status_code=403, detail="Training access denied")
    return search(request.query, request.project_id, top_k=request.top_k)