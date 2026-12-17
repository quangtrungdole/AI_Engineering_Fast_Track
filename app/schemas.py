"""Pydantic contracts for the meeting-analysis API and model output."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, ConfigDict, Field


class MeetingAnalysisRequest(BaseModel):
    meeting_text: str = Field(min_length=1, max_length=50_000)


class ActionItem(BaseModel):
    owner: str | None = None
    action: str = Field(min_length=1)
    due_date: date | None = None


class MeetingAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str = Field(min_length=1)
    decisions: list[str] = Field(default_factory=list)
    actions: list[ActionItem] = Field(default_factory=list)


class MeetingAnalysisResponse(MeetingAnalysis):
    input_tokens: int
    output_tokens: int
    price: float


class RAGRequest(BaseModel):
    project_id: str = Field(min_length=1)
    question: str = Field(min_length=1)
    top_k: int = Field(default=5, ge=1, le=50)


class Citation(BaseModel):
    doc_id: str
    project_id: str
    source_path: str
    text: str
    chunk_index: int


class GroundedAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: str | None


class RAGResponse(BaseModel):
    answer: str | None
    citations: list[Citation]
    input_tokens: int
    output_tokens: int
    price: float
