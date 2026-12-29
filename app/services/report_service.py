"""Authorized report revision and delivery lifecycle."""

from __future__ import annotations

import uuid
import os
from typing import Any

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from app.services.auth import User, require_project_access, require_project_manager
from app.services.vector_store import _connect
from app.agent_logging import log_workflow_step


def _report_or_404(cursor: Any, report_id: int, user: User) -> tuple[Any, ...]:
    cursor.execute(
        "SELECT id, project_id, title, current_revision, status, created_at, updated_at FROM reports "
        "WHERE id = %s AND deleted_at IS NULL FOR UPDATE", (report_id,),
    )
    report = cursor.fetchone()
    if report is None:
        raise HTTPException(status_code=404, detail="Report not found")
    require_project_access(user, report[1])
    return report


def create_report(
    user: User, *, project_id: str, title: str, content: dict[str, Any],
    references: list[dict[str, Any]] | None = None,
    conflicts: list[dict[str, Any]] | None = None,
    complete: bool = False, agent_name: str | None = None,
    session_id: uuid.UUID | None = None,
) -> int:
    project_id = project_id.upper()
    require_project_access(user, project_id)
    with _connect() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                "INSERT INTO reports (project_id, title) VALUES (%s, %s) RETURNING id",
                (project_id, title),
            )
            inserted = cursor.fetchone()
            if inserted is None:
                raise RuntimeError("Report insert did not return an identifier")
            report_id = inserted[0]
            cursor.execute(
                "INSERT INTO report_revisions (report_id, revision, content, \"references\", conflicts, "
                "complete, author_user_id, author_agent, updater_user_id, session_id) "
                "VALUES (%s, 1, %s, %s, %s, %s, %s, %s, %s, %s)",
                (report_id, Jsonb(content), Jsonb(references or []), Jsonb(conflicts or []), complete,
                 user.id, agent_name, user.id, session_id),
            )
            cursor.execute(
                "INSERT INTO action_audit (user_id, session_id, action, project_id, resource_type, resource_id, outcome) "
                "VALUES (%s, %s, 'report_created', %s, 'report', %s, 'success')",
                (user.id, session_id, project_id, str(report_id)),
            )
        conn.commit()
    log_workflow_step("report_create", user_id=user.id, session_id=session_id, outcome="completed")
    return report_id


def update_report(
    user: User, report_id: int, *, title: str, content: dict[str, Any],
    references: list[dict[str, Any]] | None = None,
    conflicts: list[dict[str, Any]] | None = None,
    complete: bool = False, agent_name: str | None = None,
    session_id: uuid.UUID | None = None,
    confirmed: bool = False,
) -> int:
    if not confirmed:
        raise HTTPException(status_code=409, detail="Explicit confirmation is required")
    with _connect() as conn:
        with conn.cursor() as cursor:
            report = _report_or_404(cursor, report_id, user)
            revision = report[3] + 1
            cursor.execute(
                "UPDATE reports SET title = %s, current_revision = %s, status = 'draft', "
                "updated_at = now() WHERE id = %s", (title, revision, report_id),
            )
            cursor.execute(
                "INSERT INTO report_revisions (report_id, revision, content, \"references\", conflicts, "
                "complete, author_user_id, author_agent, updater_user_id, session_id) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (report_id, revision, Jsonb(content), Jsonb(references or []), Jsonb(conflicts or []), complete,
                 user.id, agent_name, user.id, session_id),
            )
            cursor.execute(
                "INSERT INTO action_audit (user_id, session_id, action, project_id, resource_type, resource_id, outcome) "
                "VALUES (%s, %s, 'report_updated', %s, 'report', %s, 'success')",
                (user.id, session_id, report[1], str(report_id)),
            )
        conn.commit()
    log_workflow_step("report_update", user_id=user.id, session_id=session_id, outcome="completed")
    return revision


def delete_report(user: User, report_id: int, *, confirmed: bool = False,
                  session_id: uuid.UUID | None = None) -> None:
    if not confirmed:
        raise HTTPException(status_code=409, detail="Explicit confirmation is required")
    with _connect() as conn:
        with conn.cursor() as cursor:
            report = _report_or_404(cursor, report_id, user)
            cursor.execute("UPDATE reports SET deleted_at = now(), updated_at = now() WHERE id = %s", (report_id,))
            cursor.execute(
                "INSERT INTO action_audit (user_id, session_id, action, project_id, resource_type, resource_id, outcome) "
                "VALUES (%s, %s, 'report_deleted', %s, 'report', %s, 'success')",
                (user.id, session_id, report[1], str(report_id)),
            )
        conn.commit()
    log_workflow_step("report_delete", user_id=user.id, session_id=session_id, outcome="completed")


def list_reports(user: User, *, session_id: uuid.UUID | None = None) -> list[dict[str, Any]]:
    with _connect() as conn:
        with conn.cursor() as cursor:
            if user.is_admin:
                cursor.execute(
                    "SELECT id, project_id, title, current_revision, status, created_at, updated_at "
                    "FROM reports WHERE deleted_at IS NULL ORDER BY id"
                )
            else:
                cursor.execute(
                    "SELECT id, project_id, title, current_revision, status, created_at, updated_at FROM reports "
                    "WHERE project_id = %s AND deleted_at IS NULL ORDER BY id", (user.allowed_project,),
                )
            rows = cursor.fetchall()
            cursor.execute(
                "INSERT INTO action_audit (user_id, session_id, action, outcome) "
                "VALUES (%s, %s, 'reports_listed', 'success')", (user.id, session_id),
            )
    log_workflow_step("report_list", user_id=user.id, session_id=session_id, outcome="completed")
    return [dict(id=row[0], project_id=row[1], title=row[2], current_revision=row[3], status=row[4],
                 created_at=row[5], updated_at=row[6]) for row in rows]


def get_report(user: User, report_id: int, *, session_id: uuid.UUID | None = None) -> dict[str, Any]:
    with _connect() as conn:
        with conn.cursor() as cursor:
            report = _report_or_404(cursor, report_id, user)
            cursor.execute(
                "SELECT r.revision, r.content, r.\"references\", r.conflicts, r.complete, r.author_user_id, "
                "r.author_agent, r.updater_user_id, r.approved_by_user_id, r.approval_status, r.approved_at, "
                "r.created_at, r.session_id, author.username, updater.username, approver.username "
                "FROM report_revisions r JOIN app_users author ON author.id = r.author_user_id "
                "JOIN app_users updater ON updater.id = r.updater_user_id "
                "LEFT JOIN app_users approver ON approver.id = r.approved_by_user_id "
                "WHERE r.report_id = %s ORDER BY r.revision", (report_id,),
            )
            revisions = cursor.fetchall()
            cursor.execute(
                "INSERT INTO action_audit (user_id, session_id, action, project_id, resource_type, resource_id, outcome) "
                "VALUES (%s, %s, 'report_viewed', %s, 'report', %s, 'success')",
                (user.id, session_id, report[1], str(report_id)),
            )
    log_workflow_step("report_view", user_id=user.id, session_id=session_id, outcome="completed")
    return {
        "id": report[0], "project_id": report[1], "title": report[2],
        "current_revision": report[3], "status": report[4],
        "created_at": report[5], "updated_at": report[6],
        "revisions": [dict(revision=r[0], content=r[1], references=r[2], conflicts=r[3],
                            complete=r[4], author_user_id=r[5], author_agent=r[6], updater_user_id=r[7],
                            approved_by_user_id=r[8], approval_status=r[9], approved_at=r[10], created_at=r[11],
                            session_id=str(r[12]) if r[12] else None, author_username=r[13],
                            updater_username=r[14], approver_username=r[15])
                      for r in revisions],
    }


def review_revision(user: User, report_id: int, revision: int, *, approve: bool, confirmed: bool = False,
                    session_id: uuid.UUID | None = None) -> None:
    if not confirmed:
        raise HTTPException(status_code=409, detail="Explicit confirmation is required")
    with _connect() as conn:
        with conn.cursor() as cursor:
            report = _report_or_404(cursor, report_id, user)
            require_project_manager(user, report[1])
            if os.getenv("W06_APPROVAL_FAILURE_MODE") == "denied":
                raise HTTPException(status_code=503, detail="Review service is unavailable")
            if revision != report[3]:
                raise HTTPException(status_code=409, detail="Only the current revision can be reviewed")
            if approve:
                cursor.execute(
                    "SELECT complete FROM report_revisions WHERE report_id = %s AND revision = %s",
                    (report_id, revision),
                )
                revision_row = cursor.fetchone()
                if revision_row is None:
                    raise HTTPException(status_code=404, detail="Report revision not found")
                validate_approvable(complete=revision_row[0])
            cursor.execute(
                "UPDATE report_revisions SET approval_status = %s, approved_by_user_id = %s, "
                "approved_at = CASE WHEN %s THEN now() ELSE NULL END "
                "WHERE report_id = %s AND revision = %s AND approval_status = 'pending'",
                ("approved" if approve else "rejected", user.id, approve, report_id, revision),
            )
            if cursor.rowcount != 1:
                raise HTTPException(status_code=409, detail="Revision has already been reviewed")
            cursor.execute("UPDATE reports SET status = %s WHERE id = %s", ("approved" if approve else "rejected", report_id))
            cursor.execute(
                "INSERT INTO action_audit (user_id, session_id, action, project_id, resource_type, resource_id, outcome) "
                "VALUES (%s, %s, %s, %s, 'report_revision', %s, 'success')",
                (user.id, session_id, "report_approved" if approve else "report_rejected", report[1],
                 f"{report_id}:{revision}"),
            )
        conn.commit()
    log_workflow_step("report_review", user_id=user.id, session_id=session_id,
                      outcome="approved" if approve else "rejected")


def validate_sendable(*, report_revision: int, requested_revision: int, complete: bool,
                      approval_status: str) -> None:
    if report_revision != requested_revision:
        raise HTTPException(status_code=409, detail="Revision is no longer current")
    if not complete:
        raise HTTPException(status_code=409, detail="Incomplete reports cannot be sent")
    if approval_status != "approved":
        raise HTTPException(status_code=409, detail="Current revision approval is required")


def validate_approvable(*, complete: bool) -> None:
    if not complete:
        raise HTTPException(status_code=409, detail="Evidence must be complete before approval")


def send_report(user: User, report_id: int, revision: int, *, recipient: str | None = None,
                send_to_real: bool = False, confirmed: bool = False,
                session_id: uuid.UUID | None = None) -> dict[str, str]:
    if not confirmed:
        raise HTTPException(status_code=409, detail="Explicit confirmation is required")
    with _connect() as conn:
        with conn.cursor() as cursor:
            report = _report_or_404(cursor, report_id, user)
            require_project_manager(user, report[1])
            cursor.execute(
                "SELECT complete, approval_status FROM report_revisions WHERE report_id = %s AND revision = %s",
                (report_id, revision),
            )
            selected = cursor.fetchone()
            if selected is None:
                raise HTTPException(status_code=404, detail="Report revision not found")
            validate_sendable(report_revision=report[3], requested_revision=revision,
                              complete=selected[0], approval_status=selected[1])
            if send_to_real:
                if not recipient or "@" not in recipient or recipient.startswith("@") or recipient.endswith("@"):
                    raise HTTPException(status_code=422, detail="A valid recipient is required")
                raise HTTPException(status_code=501, detail="Real email delivery is not configured")
            cursor.execute(
                "INSERT INTO action_audit (user_id, session_id, action, project_id, resource_type, resource_id, outcome, details) "
                "VALUES (%s, %s, %s, %s, 'report', %s, 'success', %s)",
                (user.id, session_id, "resend" if report[4] == "sent" else "send", report[1], str(report_id),
                 Jsonb({"revision": revision, "destination": "real" if send_to_real else "mock"})),
            )
            cursor.execute("UPDATE reports SET status = 'sent', updated_at = now() WHERE id = %s", (report_id,))
        conn.commit()
    log_workflow_step("report_send", user_id=user.id, session_id=session_id, outcome="completed")
    return {"message": "Report sent successfully", "destination": "real" if send_to_real else "mock"}