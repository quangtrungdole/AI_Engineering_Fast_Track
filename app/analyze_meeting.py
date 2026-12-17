"""HTTP endpoint for structured meeting-note extraction."""

from fastapi import APIRouter, HTTPException

from app.schemas import MeetingAnalysisRequest, MeetingAnalysisResponse
from app.services.llm import LLMServiceUnavailableError, get_llm_service
from app.services.openai_service import (
    ModelResponseError,
    ModelServiceError,
)

router = APIRouter(tags=["meetings"])


@router.post("/analyze-meeting", response_model=MeetingAnalysisResponse)
def analyze_meeting_endpoint(payload: MeetingAnalysisRequest) -> MeetingAnalysisResponse:
    try:
        result = get_llm_service().analyze_meeting(payload.meeting_text)
        return MeetingAnalysisResponse(
            **result.output.model_dump(),
            input_tokens=result.usage.input_tokens,
            output_tokens=result.usage.output_tokens,
            price=result.usage.price,
        )
    except LLMServiceUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ModelResponseError as exc:
        raise HTTPException(status_code=502, detail="Model returned an invalid response") from exc
    except ModelServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.public_message) from exc
