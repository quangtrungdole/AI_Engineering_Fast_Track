from datetime import date

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.mcp.tools.jira_tools import JiraTools
from app.mock_jira import ISSUES


def test_project_info_is_source_backed_and_audited():
    tools = JiraTools("ALPHA")

    result = tools.get_project_info("ALPHA")

    assert result == {"project_key": "ALPHA", "issue_count": 10}
    assert tools.invocations[0].model_dump() == {
        "name": "get_project_info",
        "arguments": {"project_key": "ALPHA"},
        "issue_keys": [],
    }


def test_sprint_issues_preserve_records_and_derive_flags():
    tools = JiraTools("ALPHA", today=date(2026, 12, 2))

    result = tools.get_sprint_issues("ALPHA", 12)
    original = next(issue for issue in ISSUES if issue["issue_key"] == "ALPHA-103")
    blocked = next(issue for issue in result if issue["issue_key"] == "ALPHA-103")

    assert len(result) == 10
    assert blocked["status"] == original["status"] == "Blocked"
    assert blocked["is_overdue"] is True
    assert blocked["is_blocker"] is True
    assert tools.invocations[0].issue_keys == [issue["issue_key"] for issue in result]


def test_issue_details_returns_source_issue_and_flags():
    tools = JiraTools("GAMMA", today=date(2026, 12, 2))

    result = tools.get_issue_details("GAMMA-103")
    source = next(issue for issue in ISSUES if issue["issue_key"] == "GAMMA-103")

    assert {key: result[key] for key in source} == source
    assert result["is_overdue"] is True
    assert result["is_blocker"] is True
    assert tools.invocations[0].issue_keys == ["GAMMA-103"]


@pytest.mark.parametrize("operation", ["project", "sprint", "issue"])
def test_unauthorized_requests_are_rejected_before_logging(operation):
    tools = JiraTools("ALPHA")

    with pytest.raises(HTTPException) as error:
        if operation == "project":
            tools.get_project_info("BETA")
        elif operation == "sprint":
            tools.get_sprint_issues("BETA", 12)
        else:
            tools.get_issue_details("BETA-101")

    assert error.value.status_code == 403
    assert tools.invocations == []


def test_read_only_tools_do_not_mutate_fixture():
    before = [dict(issue) for issue in ISSUES]
    tools = JiraTools("ALPHA", today=date(2026, 12, 2))

    tools.get_sprint_issues("ALPHA", 12)
    tools.get_issue_details("ALPHA-103")

    assert ISSUES == before


def test_tool_arguments_are_validated_before_access():
    tools = JiraTools("ALPHA")

    with pytest.raises(ValidationError):
        tools.get_sprint_issues("ALPHA", 0)
    with pytest.raises(ValidationError):
        tools.get_issue_details("not-an-issue-key")

    assert tools.invocations == []


def test_oversized_sprint_result_is_rejected_without_audit(monkeypatch):
    from app.mcp.tools import jira_tools

    issue = dict(ISSUES[0])
    issue["project_id"] = "ALPHA"
    issue["sprint_id"] = 12
    monkeypatch.setattr(
        jira_tools.mock_jira,
        "get_sprint_issues",
        lambda *_args: [{**issue, "issue_key": f"ALPHA-{index}"} for index in range(101)],
    )
    tools = JiraTools("ALPHA")

    with pytest.raises(HTTPException) as error:
        tools.get_sprint_issues("ALPHA", 12)

    assert error.value.status_code == 413
    assert tools.invocations == []
