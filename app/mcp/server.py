"""Project-authorized MCP server for W06 evidence tools."""

import json
import uuid
from typing import Any

from fastapi import HTTPException
from mcp.server.fastmcp import FastMCP

from app.mcp.tools.jira_tools import JiraTools
from app.schemas import RAGRequest
from app.services import report_service
from app.services.auth import User, require_project_access
from app.services.rag_service import answer_question
from app.services.report_generation import generate_report, resolve_pending_report
from app.services.vector_store import _connect

mcp = FastMCP("W06 Evidence Report Tools")


def _authorized_user(user_id: int, project_id: str, session_id: str) -> tuple[User, uuid.UUID]:
    try:
        session = uuid.UUID(session_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid session identifier") from exc
    with _connect() as conn, conn.cursor() as cursor:
        cursor.execute(
            "SELECT id, username, allowed_project, is_admin, is_active, role "
            "FROM app_users WHERE id = %s", (user_id,),
        )
        row = cursor.fetchone()
    if row is None or not row[4]:
        raise HTTPException(status_code=401, detail="User is unavailable")
    user = User(id=row[0], username=row[1], allowed_project=row[2], is_admin=row[3], role=row[5])
    require_project_access(user, project_id)
    return user, session


def _audit_tool(user: User, session: uuid.UUID, action: str, project_id: str, outcome: str) -> None:
    from app.agent_logging import log_workflow_step

    log_workflow_step(action, user_id=user.id, session_id=session, outcome=outcome)
    with _connect() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                "INSERT INTO action_audit (user_id, session_id, action, project_id, outcome) "
                "VALUES (%s, %s, %s, %s, %s)",
                (user.id, session, action, project_id, outcome),
            )
        conn.commit()


@mcp.tool()
def retrieve_project_documents(user_id: int, project_id: str, session_id: str, question: str) -> str:
    """Retrieve project-scoped RAG evidence for a user/session."""
    user, session = _authorized_user(user_id, project_id, session_id)
    try:
        result = answer_question(RAGRequest(project_id=project_id, question=question), project_id)
    except Exception:
        _audit_tool(user, session, "document_retrieval", project_id, "failed")
        raise
    _audit_tool(user, session, "document_retrieval", project_id, "success")
    return json.dumps(result.model_dump(mode="json"))


@mcp.tool()
def retrieve_jira_project(user_id: int, project_id: str, session_id: str) -> str:
    """Retrieve authorized Jira project metadata."""
    user, session = _authorized_user(user_id, project_id, session_id)
    try:
        result = JiraTools(project_id).get_project_info(project_id)
    except Exception:
        _audit_tool(user, session, "jira_project_retrieval", project_id, "failed")
        raise
    _audit_tool(user, session, "jira_project_retrieval", project_id, "success")
    return json.dumps(result)


@mcp.tool()
def retrieve_jira_sprint(user_id: int, project_id: str, session_id: str, sprint_id: int) -> str:
    """Retrieve authorized Jira issues for a sprint."""
    user, session = _authorized_user(user_id, project_id, session_id)
    try:
        result = JiraTools(project_id).get_sprint_issues(project_id, sprint_id)
    except Exception:
        _audit_tool(user, session, "jira_sprint_retrieval", project_id, "failed")
        raise
    _audit_tool(user, session, "jira_sprint_retrieval", project_id, "success")
    return json.dumps(result)


@mcp.tool()
def retrieve_jira_issue_details(user_id: int, project_id: str, session_id: str,
                                issue_key: str) -> str:
    """Retrieve one issue from the authenticated user's authorized Jira project."""
    user, session = _authorized_user(user_id, project_id, session_id)
    try:
        result = JiraTools(project_id).get_issue_details(issue_key)
    except Exception:
        _audit_tool(user, session, "jira_issue_details_retrieval", project_id, "failed")
        raise
    _audit_tool(user, session, "jira_issue_details_retrieval", project_id, "success")
    return json.dumps(result)


@mcp.tool()
async def create_evidence_report(user_id: int, project_id: str, session_id: str,
                                 request: str, title: str, sprint_id: int | None = None) -> str:
    """Create an evidence report for the authenticated caller's authorized project."""
    user, session = _authorized_user(user_id, project_id, session_id)
    from app.agent_logging import log_workflow_step

    log_workflow_step("report_create_tool", user_id=user.id, session_id=session, outcome="started")
    project = project_id.upper()
    expected_title = (f"project_{project}_sprint_{sprint_id}_report" if sprint_id
                      else f"project_{project}_report")
    if title != expected_title:
        return json.dumps({"status": "invalid_title", "message": "The report title does not match the required format."})
    result = await generate_report(user, project_id=project, session_id=session, request=request,
                                   title=title, sprint_id=sprint_id)
    if result.get("status") != "completed":
        log_workflow_step("report_create_tool", user_id=user.id, session_id=session,
                          outcome=result.get("status", "failed"))
        return json.dumps(result)
    report = report_service.get_report(user, result["report_id"], session_id=session)
    current: dict[str, Any] = next((revision for revision in report["revisions"]
                                    if revision["revision"] == report["current_revision"]), {})
    _audit_tool(user, session, "report_create", project, "success")
    return json.dumps({"status": "completed", "report_id": report["id"],
                       "title": report["title"], "revision": report["current_revision"],
                       "complete": current.get("complete", False),
                       "references": current.get("references", []),
                       "view_url": f"/view/reports.html?report={report['id']}"})


@mcp.tool()
def resolve_oversized_report(user_id: int, project_id: str, session_id: str, compress: bool) -> str:
    """Compress pending evidence or stop report creation for this authenticated session."""
    user, session = _authorized_user(user_id, project_id, session_id)
    result = resolve_pending_report(user, project_id=project_id, session_id=session, compress=compress)
    if result.get("status") == "completed":
        report = report_service.get_report(user, result["report_id"], session_id=session)
        revision = next(item for item in report["revisions"]
                        if item["revision"] == report["current_revision"])
        result.update({"title": report["title"], "revision": report["current_revision"],
                       "references": revision["references"],
                       "view_url": f"/view/reports.html?report={report['id']}"})
    return json.dumps(result)


@mcp.tool()
def get_report_status(user_id: int, project_id: str, session_id: str, report_id: int) -> str:
    """Return the authorized report's current revision and approval/send status."""
    user, session = _authorized_user(user_id, project_id, session_id)
    from app.agent_logging import log_workflow_step

    log_workflow_step("report_status", user_id=user.id, session_id=session, outcome="started")
    report = report_service.get_report(user, report_id, session_id=session)
    revision = next((item for item in report["revisions"]
                     if item["revision"] == report["current_revision"]), None)
    if revision is None:
        raise RuntimeError("Current report revision is unavailable")
    log_workflow_step("report_status", user_id=user.id, session_id=session, outcome="completed")
    return json.dumps({"report_id": report_id, "project_id": report["project_id"],
                       "title": report["title"], "revision": report["current_revision"],
                       "complete": revision["complete"],
                       "approval_status": revision["approval_status"],
                       "status": report["status"]})


@mcp.tool()
def send_approved_report(user_id: int, project_id: str, session_id: str,
                         report_id: int) -> str:
    """Send only the complete, currently approved revision to the mock destination."""
    user, session = _authorized_user(user_id, project_id, session_id)
    from app.agent_logging import log_workflow_step

    log_workflow_step("report_send", user_id=user.id, session_id=session, outcome="started")
    report = report_service.get_report(user, report_id, session_id=session)
    revision_number = report["current_revision"]
    revision = next((item for item in report["revisions"]
                     if item["revision"] == revision_number), None)
    if revision is None:
        return json.dumps({"status": "unavailable", "message": "I could not verify the current report revision."})
    if revision["approval_status"] != "approved":
        return json.dumps({"status": "blocked", "revision": revision_number,
                           "approval_status": revision["approval_status"],
                           "message": "The current revision must be approved by an authorized project manager before sending."})
    if not revision["complete"]:
        return json.dumps({"status": "blocked", "revision": revision_number,
                           "message": "The current report revision is incomplete and cannot be sent."})
    result = report_service.send_report(user, report_id, revision_number, recipient=None,
                                        send_to_real=False, confirmed=True, session_id=session)
    _audit_tool(user, session, "report_send", project_id, "success")
    log_workflow_step("report_send", user_id=user.id, session_id=session, outcome="completed")
    return json.dumps({"status": "sent", "revision": revision_number,
                       "destination": result["destination"]})


if __name__ == "__main__":
    mcp.run(transport="stdio")