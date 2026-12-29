"""Typed, read-only local tools for the synthetic Jira fixture."""

from __future__ import annotations

import json
import os
from datetime import date
from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app import mock_jira

MAX_TOOL_RESULT_BYTES = 16_384


class ProjectInfoInput(BaseModel):
    project_key: str = Field(pattern=r"^[A-Z]+$")


class SprintIssuesInput(ProjectInfoInput):
    sprint_id: int = Field(gt=0)


class IssueDetailsInput(BaseModel):
    issue_key: str = Field(pattern=r"^[A-Z]+-\d+$")


class ProjectInfoOutput(BaseModel):
    project_key: str
    issue_count: int = Field(ge=0)


class IssueEvidence(BaseModel):
    model_config = ConfigDict(extra="allow")

    issue_key: str
    project_id: str
    status: str
    is_overdue: bool
    is_blocker: bool


class ToolInvocation(BaseModel):
    name: str
    arguments: dict[str, Any]
    issue_keys: list[str]


class JiraTools:
    """Dispatch authorized calls to the local Jira fixture and audit results."""

    def __init__(self, allowed_project: str, *, today: date | None = None):
        self.allowed_project = allowed_project
        self.today = today or date.today()
        self.invocations: list[ToolInvocation] = []

    def _authorize(self, project_key: str) -> None:
        if project_key != self.allowed_project:
            raise HTTPException(status_code=403, detail="Training access denied")
        if os.getenv("W06_MOCK_JIRA_FAILURE_MODE") == "timeout":
            raise TimeoutError("Injected Jira timeout")

    def get_project_info(self, project_key: str) -> dict[str, Any]:
        project_key = ProjectInfoInput(project_key=project_key).project_key
        self._authorize(project_key)
        result = ProjectInfoOutput.model_validate(
            mock_jira.get_project_info(project_key, self.allowed_project)
        ).model_dump()
        self._record("get_project_info", {"project_key": project_key}, [])
        return result

    def get_sprint_issues(self, project_key: str, sprint_id: int) -> list[dict[str, Any]]:
        inputs = SprintIssuesInput(project_key=project_key, sprint_id=sprint_id)
        project_key, sprint_id = inputs.project_key, inputs.sprint_id
        self._authorize(project_key)
        issues = mock_jira.get_sprint_issues(project_key, sprint_id, self.allowed_project)
        evidence = [self._with_flags(issue) for issue in issues]
        self._validate_result_size(evidence)
        self._record("get_sprint_issues", {"project_key": project_key, "sprint_id": sprint_id},
                     [issue["issue_key"] for issue in evidence])
        return evidence

    def get_issue_details(self, issue_key: str) -> dict[str, Any]:
        issue_key = IssueDetailsInput(issue_key=issue_key).issue_key
        found = next((item for item in mock_jira.ISSUES if item["issue_key"] == issue_key), None)
        if found is None:
            raise HTTPException(status_code=404, detail="Issue not found")
        self._authorize(found["project_id"])
        result = self._with_flags(mock_jira.get_issue_details(issue_key, self.allowed_project))
        self._validate_result_size(result)
        self._record("get_issue_details", {"issue_key": issue_key}, [result["issue_key"]])
        return result

    def _with_flags(self, issue: dict[str, Any]) -> dict[str, Any]:
        result = dict(issue)
        due_date = date.fromisoformat(result["due_date"]) if result.get("due_date") else None
        result["is_overdue"] = bool(due_date and due_date < self.today and result.get("status") != "Done")
        result["is_blocker"] = bool(result.get("blocker") or result.get("status") == "Blocked")
        return IssueEvidence.model_validate(result).model_dump()

    def _record(self, name: str, arguments: dict[str, Any], issue_keys: list[str]) -> None:
        self.invocations.append(ToolInvocation(name=name, arguments=arguments, issue_keys=issue_keys))

    @staticmethod
    def _validate_result_size(result: Any) -> None:
        if len(json.dumps(result, ensure_ascii=False).encode("utf-8")) > MAX_TOOL_RESULT_BYTES:
            raise HTTPException(status_code=413, detail="Jira tool result exceeds the size limit")