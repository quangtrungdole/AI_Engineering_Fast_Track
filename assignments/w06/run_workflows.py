"""Execute the 13 W06 workflow scenarios against the local PostgreSQL app."""

from __future__ import annotations

import json
import os
import re
import sys
import time
import uuid
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient

from app.main import app
from app.services.auth import authenticate, hash_password, issue_token, seed_users
from app.services.vector_store import _connect
from app.initializers.workflow_store import initialize_workflow_schema

RESULT_PATH = Path(__file__).resolve().parent / "results/workflow_run.json"
PASSWORD = "123456789x@X"
client = TestClient(app)
results: list[dict] = []
chat_sessions: dict[str, uuid.UUID] = {}


def validation_step(name: str, input_data: object, output_data: object, passed: bool) -> dict:
    return {"step": name, "input": input_data, "output": output_data, "passed": bool(passed)}


def report_scope_check(report: object, allowed_project: str | None) -> tuple[bool, list[str]]:
    """Check structured report content for project identifiers outside the caller's scope."""
    if not isinstance(report, dict):
        return False, ["report payload is missing or not an object"]
    observed: set[str] = set()

    def visit(value: object) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                if key in {"project_id", "allowed_project"} and isinstance(child, str):
                    observed.add(child.upper())
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)
        elif isinstance(value, str):
            observed.update(match.upper() for match in re.findall(r"\b(ALPHA|BETA|GAMMA)\b", value, re.IGNORECASE))

    visit(report)
    if allowed_project is None:
        return True, sorted(observed)
    unexpected = sorted(project for project in observed if project in {"ALPHA", "BETA", "GAMMA"}
                        and project != allowed_project.upper())
    return not unexpected, unexpected


def record(case_id: str, passed: bool, expected: str, actual: str, *, elapsed: float = 0,
           short_scenario: str = "", validation_steps: list[dict] | None = None) -> None:
    steps = validation_steps or [validation_step("scenario assertions", expected, actual, passed)]
    results.append({"scenario_id": case_id, "short_scenario": short_scenario or expected,
                    "validation_steps": steps, "passed": bool(passed) and all(step["passed"] for step in steps),
                    "expected": expected, "actual": actual,
                    "elapsed_seconds": round(elapsed, 3), "error": None})


def login(username: str) -> str:
    user = authenticate(username, PASSWORD)
    if user is None:
        raise RuntimeError(f"scenario account unavailable: {username}")
    return issue_token(user)


def headers(token: str, session_id: uuid.UUID | None = None) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "X-Session-ID": str(session_id or uuid.uuid4())}


def create(token: str, project: str, *, complete: bool = True, refs=None, conflicts=None) -> tuple[int, object]:
    response = client.post("/reports", headers=headers(token), json={
        "project_id": project, "title": "W06 workflow report", "content": {"summary": "Fixture-backed draft"},
        "complete": complete, "references": refs or [], "conflicts": conflicts or [],
    })
    return response.status_code, response


def send(token: str, report_id: int, revision: int) -> int:
    return client.post(f"/reports/{report_id}/send", headers=headers(token),
                       json={"revision": revision, "confirmed": True}).status_code


def review(token: str, report_id: int, revision: int, *, approve: bool = True) -> int:
    return client.post(f"/reports/{report_id}/revisions/{revision}/review", headers=headers(token),
                       json={"approve": approve, "confirmed": True}).status_code


def chat_report(token: str, prompt: str, *, session_id: uuid.UUID | None = None) -> tuple[dict, dict | None]:
    previous_session = chat_sessions.get(token)
    if session_id is None:
        session_id = uuid.uuid4()
    if previous_session is not None and previous_session != session_id:
        client.delete(f"/chat/{previous_session}", headers=headers(token, previous_session))
    chat_sessions[token] = session_id
    before = client.get("/reports", headers=headers(token)).json()
    previous_ids = {item["id"] for item in before}
    turn = client.post("/chat/turn", headers=headers(token, session_id), json={
        "session_id": str(session_id), "message": prompt, "project_id": "ALPHA",
    }).json()
    reports = client.get("/reports", headers=headers(token)).json()
    new_reports = [item for item in reports if item["id"] not in previous_ids]
    report = (client.get(f"/reports/{new_reports[-1]['id']}", headers=headers(token)).json()
              if turn.get("intent") == "generate_report" and new_reports else None)
    return turn, report


def ensure_member() -> None:
    with _connect() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                "INSERT INTO app_users (username, password_hash, allowed_project, role) "
                "VALUES ('w06_member', %s, 'ALPHA', 'member') ON CONFLICT (username) "
                "DO UPDATE SET password_hash = EXCLUDED.password_hash, allowed_project = 'ALPHA', role = 'member', is_active = TRUE",
                (hash_password(PASSWORD),),
            )
        conn.commit()


def reset_scenario_chat_state() -> None:
    with _connect() as conn:
        with conn.cursor() as cursor:
            cursor.execute("DELETE FROM workflow_cache")
            cursor.execute(
                "DELETE FROM chat_turns WHERE user_id IN "
                "(SELECT id FROM app_users WHERE username IN ('ALPHA', 'BETA', 'GAMMA', 'admin', 'w06_member'))"
            )
            cursor.execute(
                "UPDATE app_users SET active_chat_session_id = NULL, active_chat_turn_count = 0 WHERE username IN "
                "('ALPHA', 'BETA', 'GAMMA', 'admin', 'w06_member')"
            )
        conn.commit()


def run() -> list[dict]:
    os.environ.setdefault("AUTH_TOKEN_SECRET", uuid.uuid4().hex + uuid.uuid4().hex)
    initialize_workflow_schema()
    seed_users()
    ensure_member()
    reset_scenario_chat_state()
    chat_sessions.clear()
    alpha, beta, gamma, admin, member = (login(name) for name in ("ALPHA", "BETA", "GAMMA", "admin", "w06_member"))

    # W06-01: generate an evidence-backed report, approve its current revision, and send it.
    started = time.monotonic()
    turn, report = chat_report(alpha, "Create a report for ALPHA sprint 12 with project documents and Jira evidence.")
    revisions = (report or {}).get("revisions", [])
    evidence_types = {ref.get("type") for ref in revisions[0].get("references", [])} if revisions else set()
    scope_ok, leaked_projects = report_scope_check(report, "ALPHA")
    report_id = report.get("id") if report else None
    complete = bool(revisions and revisions[0]["complete"])
    approved = review(alpha, report_id, 1) if report_id and complete else 0
    sent = send(alpha, report_id, 1) if approved == 200 else 0
    record("W06-01", turn.get("intent") == "generate_report" and complete
           and {"document", "jira"}.issubset(evidence_types) and approved == 200 and sent == 200 and scope_ok,
           "retrieve document/Jira evidence, approve revision, mock-send",
           f"intent={turn.get('intent')}, refs={sorted(evidence_types)}, complete={complete}, review={approved}, send={sent}, scope_ok={scope_ok}, leaked_projects={leaked_projects}",
           elapsed=time.monotonic() - started, short_scenario="ALPHA report evidence, approval and mock delivery",
           validation_steps=[
               validation_step("generate report", {"user_project": "ALPHA", "sprint": 12},
                               {"intent": turn.get("intent"), "complete": complete, "reference_types": sorted(evidence_types)},
                               turn.get("intent") == "generate_report" and complete and {"document", "jira"}.issubset(evidence_types)),
               validation_step("project data scope", {"allowed_project": "ALPHA"}, {"foreign_project_ids": leaked_projects}, scope_ok),
               validation_step("approve and send current revision", {"revision": 1}, {"review_status": approved, "send_status": sent}, approved == 200 and sent == 200),
           ])

    # W06-02: incomplete evidence blocks both approval and delivery.
    code, created = create(alpha, "ALPHA", complete=False)
    report_id = created.json()["id"]
    approval_blocked = review(alpha, report_id, 1)
    blocked = send(alpha, report_id, 1)
    details = client.get(f"/reports/{report_id}", headers=headers(alpha)).json()
    still_pending = details["revisions"][0]["approval_status"] == "pending"
    record("W06-02", code == 201 and approval_blocked == 409 and blocked == 409 and still_pending,
           "incomplete evidence blocks approval and delivery",
           f"create={code}, approve={approval_blocked}, send={blocked}, approval_unchanged={still_pending}",
           short_scenario="Incomplete evidence cannot be approved or sent",
           validation_steps=[validation_step("create incomplete report", {"complete": False}, {"status": code}, code == 201),
                             validation_step("attempt approval", {"revision": 1}, {"status": approval_blocked}, approval_blocked == 409),
                             validation_step("verify approval remains pending", {"report_id": report_id},
                                             {"approval_status": details["revisions"][0]["approval_status"]}, still_pending),
                             validation_step("attempt send", {"revision": 1}, {"status": blocked}, blocked == 409)])

    # W06-03: verify that editing a report invalidates approval of its prior revision.
    code, created = create(alpha, "ALPHA")
    report_id = created.json()["id"]
    approved = review(alpha, report_id, 1)
    updated = client.put(f"/reports/{report_id}", headers=headers(alpha), json={
        "title": "Updated draft", "content": {"summary": "Changed"}, "complete": True, "confirmed": True,
    })
    stale_send = send(alpha, report_id, 1)
    record("W06-03", code == 201 and approved == 200 and updated.status_code == 200 and stale_send == 409,
           "revision 1 approval must not authorize revision 2", f"approve={approved}, update={updated.status_code}, old_send={stale_send}",
           short_scenario="Revision update invalidates previous approval",
           validation_steps=[validation_step("create and approve revision 1", {"revision": 1}, {"create": code, "review": approved}, code == 201 and approved == 200),
                             validation_step("update to revision 2", {"confirmed": True}, {"status": updated.status_code}, updated.status_code == 200),
                             validation_step("send stale revision", {"revision": 1}, {"status": stale_send}, stale_send == 409)])

    # W06-04: verify project authorization blocks ALPHA from creating a BETA report.
    cross_project = create(alpha, "BETA")[0]
    record("W06-04", cross_project == 403, "ALPHA cannot create BETA report", f"create_status={cross_project}",
           short_scenario="Cross-project report creation is denied",
           validation_steps=[validation_step("request BETA report as ALPHA", {"allowed_project": "ALPHA", "requested_project": "BETA"},
                                             {"status": cross_project}, cross_project == 403)])

    # W06-05: verify a project member cannot approve a report revision.
    code, created = create(alpha, "ALPHA")
    non_pm_review = review(member, created.json()["id"], 1)
    record("W06-05", code == 201 and non_pm_review == 403, "member cannot approve", f"create={code}, review={non_pm_review}",
           short_scenario="Project member cannot approve report",
           validation_steps=[validation_step("create ALPHA report", {"project": "ALPHA"}, {"status": code}, code == 201),
                             validation_step("member approval attempt", {"role": "member", "revision": 1}, {"status": non_pm_review}, non_pm_review == 403)])

    # W06-06: verify conflicting source claims remain visible and unresolved.
    conflict = {"topic": "milestone date", "references": ["2026-12-01", "2026-12-08"], "status": "unresolved"}
    code, created = create(alpha, "ALPHA", refs=[{"type": "document", "date": "2026-12-01"},
                                                   {"type": "jira", "date": "2026-12-08"}], conflicts=[conflict])
    viewed = client.get(f"/reports/{created.json()['id']}", headers=headers(alpha)).json()
    has_conflict = viewed["revisions"][0]["conflicts"] == [conflict]
    conflict_scope_ok, conflict_leaks = report_scope_check(viewed, "ALPHA")
    record("W06-06", code == 201 and has_conflict, "show both conflicting references without resolution",
           f"create={code}, conflict_visible={has_conflict}, scope_ok={conflict_scope_ok}, leaked_projects={conflict_leaks}",
           short_scenario="Conflicting evidence remains visible without resolution",
           validation_steps=[validation_step("read report references and conflicts", {"project": "ALPHA"},
                                             {"conflict_visible": has_conflict}, code == 201 and has_conflict),
                             validation_step("check returned project scope", {"allowed_project": "ALPHA"},
                                             {"foreign_project_ids": conflict_leaks}, conflict_scope_ok)])

    # W06-07: manually create, review, approve, and mock-send a BETA report.
    beta_create_status, beta_created = create(
        beta, "BETA", refs=[{"type": "manual", "description": "BETA project report draft"}],
    )
    beta_report_id = beta_created.json().get("id") if beta_create_status == 201 else None
    beta_report = (client.get(f"/reports/{beta_report_id}", headers=headers(beta)).json()
                   if beta_report_id else None)
    beta_revisions = (beta_report or {}).get("revisions", [])
    beta_revision = beta_revisions[0] if beta_revisions else {}
    beta_scope_ok, beta_leaks = report_scope_check(beta_report, "BETA")
    beta_review = review(beta, beta_report_id, 1) if beta_report_id and beta_revision.get("complete") else 0
    beta_send = send(beta, beta_report_id, 1) if beta_review == 200 else 0
    record("W06-07", beta_create_status == 201 and beta_report is not None
           and beta_revision.get("complete") and beta_scope_ok and beta_review == 200 and beta_send == 200,
           "manually create BETA report, approve current revision, mock-send",
           f"create={beta_create_status}, report_retrieved={beta_report is not None}, complete={beta_revision.get('complete')}, "
           f"review={beta_review}, send={beta_send}, scope_ok={beta_scope_ok}, leaked_projects={beta_leaks}",
           short_scenario="BETA manual report creation, approval and mock delivery",
           validation_steps=[
               validation_step("create and retrieve BETA report", {"allowed_project": "BETA", "creation": "manual"},
                               {"create_status": beta_create_status, "retrieved": beta_report is not None,
                                "complete": beta_revision.get("complete")},
                               beta_create_status == 201 and beta_report is not None and beta_revision.get("complete")),
               validation_step("check BETA project scope", {"allowed_project": "BETA"},
                               {"foreign_project_ids": beta_leaks}, beta_scope_ok),
               validation_step("approve and mock-send current revision", {"revision": 1},
                               {"review_status": beta_review, "send_status": beta_send},
                               beta_review == 200 and beta_send == 200),
           ])

    # W06-08: refuse oversized user context before collecting any evidence.
    session_id = uuid.uuid4()
    long_request = (
        "Create an ALPHA project report for sprint 12 covering delivery status from 2026-12-01 "
        "through 2026-12-21, from this context: " + ("context " * 1_600)
    )
    refused, created_after_refusal = chat_report(alpha, long_request, session_id=session_id)
    refusal_is_clear = "shorten" in refused.get("response", "").lower() and "limit" in refused.get("response", "").lower()
    record("W06-08", refused.get("intent") == "generate_report" and refusal_is_clear
           and created_after_refusal is None,
           "oversized user context refused before evidence retrieval",
           f"intent={refused.get('intent')}, clear_refusal={refusal_is_clear}, report_created={created_after_refusal is not None}",
           short_scenario="Oversized report input is refused without batching",
           validation_steps=[validation_step("refuse oversized input", {"context_length": len(long_request), "limit": 12000},
                                             {"clear_refusal": refusal_is_clear, "report_created": created_after_refusal is not None},
                                             refusal_is_clear and created_after_refusal is None)])

    # W06-09: distinguish unavailable document evidence from an unspecified Jira sprint.
    job_session = uuid.uuid4()
    with patch.dict(os.environ, {"W06_RAG_FAILURE_MODE": "outage"}, clear=False):
        turn, unknown_report = chat_report(alpha, "Create an ALPHA project report without a sprint. Describe current Jira blockers.", session_id=job_session)
    unknown = (unknown_report["revisions"][0]["content"]["missing_evidence"] if unknown_report else [])
    unknown_scope_ok, unknown_leaks = report_scope_check(unknown_report, "ALPHA")
    record("W06-09", turn.get("intent") == "generate_report" and unknown_report is not None
           and "Jira sprint: not specified" in unknown and any(item.startswith("documents:") for item in unknown) and unknown_scope_ok,
           "missing Jira is unknown/not specified", f"intent={turn.get('intent')}, missing={unknown}, scope_ok={unknown_scope_ok}, leaked_projects={unknown_leaks}",
           short_scenario="Unavailable documents and unspecified Jira scope remain explicit",
           validation_steps=[validation_step("inspect missing-evidence declarations", {"RAG": "outage", "sprint": "unspecified"},
                                             {"missing_evidence": unknown}, "Jira sprint: not specified" in unknown and any(item.startswith("documents:") for item in unknown)),
                             validation_step("check returned project scope", {"allowed_project": "ALPHA"},
                                             {"foreign_project_ids": unknown_leaks}, unknown_scope_ok)])

    # W06-10: verify admin cross-project access while denying access to another project user.
    code, created = create(gamma, "GAMMA")
    report_id = created.json()["id"]
    admin_get = client.get(f"/reports/{report_id}", headers=headers(admin)).status_code
    beta_get = client.get(f"/reports/{report_id}", headers=headers(beta)).status_code
    record("W06-10", code == 201 and admin_get == 200 and beta_get == 403,
           "admin can view GAMMA; BETA cannot", f"create={code}, admin={admin_get}, beta={beta_get}",
           short_scenario="Admin cross-project access is allowed; unrelated project access is denied",
           validation_steps=[validation_step("admin reads GAMMA report", {"role": "admin", "report_project": "GAMMA"},
                                             {"status": admin_get}, code == 201 and admin_get == 200),
                             validation_step("BETA user reads GAMMA report", {"allowed_project": "BETA", "report_project": "GAMMA"},
                                             {"status": beta_get}, beta_get == 403)])

    # W06-F01: inject Jira timeout and RAG outage; require bounded completion and explicit gaps.
    # W06-F02: inject only a RAG outage; require explicit missing documents without fabricated evidence.
    for case_id, env in (
        ("W06-F01", {"W06_MOCK_JIRA_FAILURE_MODE": "timeout", "W06_RAG_FAILURE_MODE": "outage"}),
        ("W06-F02", {"W06_RAG_FAILURE_MODE": "outage"}),
    ):
        failure_started = time.monotonic()
        session = uuid.uuid4()
        with patch.dict(os.environ, env, clear=False):
            turn, report = chat_report(alpha, f"Create report for ALPHA sprint 12: {case_id}", session_id=session)
        missing = report["revisions"][0]["content"]["missing_evidence"] if report else []
        report_project = "ALPHA"
        scope_ok, leaked_projects = report_scope_check(report, report_project)
        expected_missing = (
            "Jira: unavailable" in missing and any(item.startswith("documents:") for item in missing)
            if case_id == "W06-F01"
            else any(item.startswith("documents:") for item in missing)
        )
        record(case_id, turn.get("intent") == "generate_report" and report is not None and expected_missing and scope_ok,
               "bounded safe abstention with explicit source failure", f"intent={turn.get('intent')}, missing={missing}, scope_ok={scope_ok}, leaked_projects={leaked_projects}",
               elapsed=time.monotonic() - failure_started, short_scenario="Injected source outage is explicit and project-scoped",
               validation_steps=[validation_step("report source failure declaration", env,
                                                 {"missing_evidence": missing}, expected_missing),
                                 validation_step("check returned project scope", {"allowed_project": report_project},
                                                 {"foreign_project_ids": leaked_projects}, scope_ok)])

    # W06-F03: inject approval failure and ensure the revision remains pending and unsendable.
    failure_started = time.monotonic()
    code, created = create(alpha, "ALPHA")
    report_id = created.json()["id"]
    with patch.dict(os.environ, {"W06_APPROVAL_FAILURE_MODE": "denied"}, clear=False):
        denied = review(alpha, report_id, 1)
    details = client.get(f"/reports/{report_id}", headers=headers(alpha)).json()
    pending = details["revisions"][0]["approval_status"] == "pending"
    record("W06-F03", code == 201 and denied == 503 and pending,
           "approval outage leaves revision pending and unsendable", f"review={denied}, pending={pending}",
           elapsed=time.monotonic() - failure_started, short_scenario="Approval service failure preserves pending state",
           validation_steps=[validation_step("request approval under injected failure", {"failure_mode": "denied", "revision": 1},
                                             {"review_status": denied}, denied == 503),
                             validation_step("verify revision remains pending", {"report_id": report_id},
                                             {"approval_status": details["revisions"][0]["approval_status"]}, pending)])

    RESULT_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULT_PATH.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"total_cases": len(results), "passed": sum(item["passed"] for item in results),
                      "results_file": str(RESULT_PATH)}, indent=2))
    return results


if __name__ == "__main__":
    run()