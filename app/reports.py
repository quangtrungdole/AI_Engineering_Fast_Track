"""Project-authorized report management API."""

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Header, Query, Response
from pydantic import BaseModel, Field

from app.services.auth import User, get_current_user
from app.services import report_service

router = APIRouter(prefix="/reports", tags=["reports"])


class ReportInput(BaseModel):
    project_id: str = Field(pattern=r"^[A-Za-z]+$")
    title: str = Field(min_length=1, max_length=300)
    content: dict[str, Any]
    references: list[dict[str, Any]] = Field(default_factory=list)
    conflicts: list[dict[str, Any]] = Field(default_factory=list)
    complete: bool = False


class ReportUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    content: dict[str, Any]
    references: list[dict[str, Any]] = Field(default_factory=list)
    conflicts: list[dict[str, Any]] = Field(default_factory=list)
    complete: bool = False
    confirmed: bool = False


class ReviewInput(BaseModel):
    approve: bool
    confirmed: bool = False


class SendInput(BaseModel):
    revision: int = Field(gt=0)
    recipient: str | None = None
    send_to_real: bool = False
    confirmed: bool = False


@router.get("")
def reports(user: User = Depends(get_current_user),
            session_id: uuid.UUID | None = Header(default=None, alias="X-Session-ID")) -> list[dict[str, Any]]:
    return report_service.list_reports(user, session_id=session_id or uuid.uuid4())


@router.post("", status_code=201)
def create_report(request: ReportInput, user: User = Depends(get_current_user),
                  session_id: uuid.UUID | None = Header(default=None, alias="X-Session-ID")) -> dict[str, int]:
    report_id = report_service.create_report(user, **request.model_dump(), session_id=session_id or uuid.uuid4())
    return {"id": report_id}


@router.get("/{report_id}")
def get_report(report_id: int, response: Response,
               user: User = Depends(get_current_user),
               session_id: uuid.UUID | None = Header(default=None, alias="X-Session-ID")) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    return report_service.get_report(user, report_id, session_id=session_id or uuid.uuid4())


@router.put("/{report_id}")
def update_report(report_id: int, request: ReportUpdate, user: User = Depends(get_current_user),
                  session_id: uuid.UUID | None = Header(default=None, alias="X-Session-ID")) -> dict[str, int]:
    revision = report_service.update_report(user, report_id, **request.model_dump(), session_id=session_id or uuid.uuid4())
    return {"revision": revision}


@router.delete("/{report_id}", status_code=204)
def delete_report(report_id: int, confirmed: bool = Query(default=False),
                  user: User = Depends(get_current_user),
                  session_id: uuid.UUID | None = Header(default=None, alias="X-Session-ID")) -> None:
    report_service.delete_report(user, report_id, confirmed=confirmed, session_id=session_id or uuid.uuid4())


@router.post("/{report_id}/revisions/{revision}/review")
def review_report(report_id: int, revision: int, request: ReviewInput,
                  user: User = Depends(get_current_user),
                  session_id: uuid.UUID | None = Header(default=None, alias="X-Session-ID")) -> dict[str, str]:
    report_service.review_revision(user, report_id, revision, approve=request.approve,
                                   confirmed=request.confirmed, session_id=session_id or uuid.uuid4())
    return {"message": "Revision review recorded"}


@router.post("/{report_id}/send")
def send_report(report_id: int, request: SendInput,
                user: User = Depends(get_current_user),
                session_id: uuid.UUID | None = Header(default=None, alias="X-Session-ID")) -> dict[str, str]:
    return report_service.send_report(user, report_id, **request.model_dump(), session_id=session_id or uuid.uuid4())