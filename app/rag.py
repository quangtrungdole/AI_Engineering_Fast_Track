"""Project-scoped search and evidence-grounded RAG routes."""
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from app.schemas import RAGRequest, RAGResponse
from app.services.openai_service import ModelResponseError, ModelServiceError
from app.services.rag_service import ProjectAccessDenied, answer_question
from app.services.vector_store import SearchResult, search
from app.services.llm import get_llm_service
from app.services.auth import User, get_current_user, require_project_access

router = APIRouter()

class SearchRequest(BaseModel):
    """Input for the Week 3 project-scoped document search endpoint."""
    query: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    top_k: int = Field(default=5, ge=1, le=50)

class JiraAgentRequest(BaseModel):
    request: str = Field(min_length=1)

class JiraAgentResponse(BaseModel):
    answer: str
    refused: bool
    tool_invocations: list[dict]
    input_tokens: int
    output_tokens: int
    price: float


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

@router.post("/jira-agent", response_model=JiraAgentResponse)
def call_jira_agent(
    request: JiraAgentRequest,
    x_allowed_project: str | None = Header(default=None),
    user: User = Depends(get_current_user),
) -> JiraAgentResponse:
    project = x_allowed_project or user.allowed_project
    if not project:
        raise HTTPException(status_code=403, detail="Training access denied")
    require_project_access(user, project)
    result = get_llm_service().run_jira_agent(
        request.request, user=user, project=project, session_id=uuid.uuid4(),
    )
    return JiraAgentResponse(
        answer=result.answer,
        refused=result.refused,
        tool_invocations=[item.model_dump() for item in result.invocations],
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
        price=result.price,
    )