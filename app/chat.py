"""Authenticated chat endpoint for the overall-task assistant."""

import uuid
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.services import chat_service
from app.services.auth import User, get_current_user

router = APIRouter(prefix="/chat", tags=["chat"])


class ChatTurn(BaseModel):
    session_id: uuid.UUID
    message: str = Field(min_length=1, max_length=120_000)
    project_id: str | None = Field(default=None, pattern=r"^[A-Za-z]+$")
    title: str | None = Field(default=None, max_length=300)
    sprint_id: int | None = Field(default=None, gt=0)


@router.post("/turn")
def chat_turn(request: ChatTurn, user: User = Depends(get_current_user)) -> dict[str, Any]:
    return chat_service.handle_turn(user, **request.model_dump())


@router.get("/session")
def current_session(user: User = Depends(get_current_user)) -> dict[str, Any]:
    session_id, turn_count = chat_service.get_or_create_session(user)
    return {"session_id": str(session_id), "turn_count": turn_count}


@router.get("/{session_id}")
def history(session_id: uuid.UUID, user: User = Depends(get_current_user)) -> list[dict[str, Any]]:
    return chat_service.session_history(user, session_id)


@router.delete("/{session_id}", status_code=204)
def reset_session(session_id: uuid.UUID, user: User = Depends(get_current_user)) -> None:
    chat_service.reset_session(user, session_id)