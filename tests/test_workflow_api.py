from fastapi.testclient import TestClient

from app.admin import UserCreate, UserUpdate
from app.main import app

client = TestClient(app)


def test_workflow_ui_pages_are_available():
    for page in ("chat.html", "reports.html", "users.html", "usage.html"):
        response = client.get(f"/view/{page}")
        assert response.status_code == 200
        assert "<html" in response.text
        for page_name in ("chat", "reports", "users", "usage"):
            assert f'href="/view/{page_name}.html"' in response.text
        assert 'id="app-version"' in response.text


def test_app_version_endpoint_uses_configured_version(monkeypatch):
    monkeypatch.setenv("APP_VERSION", "1.2.3")
    response = client.get("/version")
    assert response.status_code == 200
    assert response.json() == {"version": "1.2.3"}


def test_root_opens_chat_and_chat_has_no_report_specific_inputs():
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "/view/chat.html"
    chat = client.get("/view/chat.html").text
    assert 'id="message"' in chat
    assert "report title" not in chat.lower()
    assert "logoutButton" in chat
    assert "resetSession()" in chat
    chat_script = client.get("/view/javascripts/app.js").text
    assert "if (!response.ok)" in chat_script
    assert "Could not reset the conversation" in chat_script
    assert 'fetch("/chat/session"' in chat_script
    assert 'session = sessionData.session_id' in chat_script
    assert "sessionStorage.setItem(\"w06session\"" not in chat_script
    assert 'Could not start a new conversation' in chat_script
    assert 'app.js?v=2' in chat
    common_script = client.get("/view/javascripts/common.js").text
    assert "crypto.randomUUID()" not in common_script
    assert 'typeof session !== "undefined"' in common_script
    assert 'headers["X-Session-ID"] = activeSessionId' in common_script
    assert "uiSession" not in common_script
    assert 'id="authDialog"' in chat
    assert "Create report" in client.get("/view/reports.html").text
    assert 'id="viewDialog"' in client.get("/view/reports.html").text
    report_page = client.get("/view/reports.html").text
    assert 'id="copyReportId"' in report_page
    assert 'id="viewReviewActions"' in report_page
    assert "review(report.id, latest.revision, approved)" in client.get(
        "/view/javascripts/reports.js"
    ).text
    reports_script = client.get("/view/javascripts/reports.js").text
    assert "revision.revision === report.current_revision" in reports_script
    assert "for (const revision of report.revisions)" not in reports_script
    common_script = client.get("/view/javascripts/common.js").text
    assert 'api(`/reports/${id}`, { cache: "no-store" })' in reports_script
    assert "payload.detail" in common_script
    assert "if (savedReportId) await view(savedReportId);" in reports_script
    assert "catch (error)" in reports_script
    assert "error.message || \"Review could not be recorded.\"" in reports_script
    assert 'notice.textContent = "Review recorded.";\n    viewDialog.close();\n    await load();' in reports_script
    assert 'const evidenceCompleteInput = document.getElementById("complete");' in reports_script
    assert "complete: evidenceCompleteInput.checked" in reports_script
    assert 'reports.js?v=8' in client.get("/view/reports.html").text
    assert 'Cannot approve this report: Evidence complete must be true.' in reports_script
    assert "Evidence complete must be true." in reports_script
    assert "if (approved && !latest.complete)" in reports_script
    assert "viewDialog.close();" in client.get(
        "/view/javascripts/reports.js"
    ).text
    assert 'window.addEventListener("pageshow"' in client.get(
        "/view/javascripts/reports.js"
    ).text
    assert "if (event.persisted && token)" in client.get(
        "/view/javascripts/reports.js"
    ).text
    reports_script = client.get("/view/javascripts/reports.js").text
    assert 'reports.js?v=8' in report_page
    assert "async function initializeReports()" in reports_script
    initializer = reports_script[reports_script.index("async function initializeReports()") :]
    assert "if (await load()) openSelectedReport();" in initializer
    assert 'id="userDialog"' in client.get("/view/users.html").text
    users_script = client.get("/view/javascripts/users.js").text
    usage_script = client.get("/view/javascripts/usage.js").text
    assert 'window.addEventListener("pageshow"' in users_script
    assert 'if (event.persisted && token) load();' in users_script
    assert 'window.addEventListener("pageshow"' in usage_script
    assert 'if (event.persisted && token) load();' in usage_script


def test_user_management_full_name_is_required_for_create_and_update():
    create = UserCreate(username="new_member", full_name="New Member", allowed_project="ALPHA",
                        password="a-long-test-password")
    update = UserUpdate(full_name="Updated Member", allowed_project="ALPHA", role="member")
    assert create.full_name == "New Member"
    assert update.full_name == "Updated Member"
    assert 'id="fullName"' in client.get("/view/users.html").text
    assert "<th>Full name</th>" in client.get("/view/users.html").text


def test_user_report_and_usage_tables_use_twenty_row_pagination():
    common = client.get("/view/javascripts/common.js").text
    assert "const pageSize = 20" in common
    reports_page = client.get("/view/reports.html").text
    reports_script = client.get("/view/javascripts/reports.js").text
    assert "<th>Report ID</th>" in reports_page
    assert "item.id" in reports_script
    assert "item.project_id" in reports_script
    for page, control in (("users", "user"), ("reports", "report"), ("usage", "usage")):
        script = client.get(f"/view/javascripts/{page}.js").text
        assert "renderPaginatedTable" in script
        assert "getPaginationControl" in script
        assert control in script
        assert "rows.appendChild(tr)" in script


def test_workflow_apis_require_bearer_authentication():
    paths = ("/auth/me", "/reports", "/chat/session", "/chat/00000000-0000-0000-0000-000000000001",
             "/admin/users", "/usage")
    for path in paths:
        response = client.get(path)
        assert response.status_code == 401

    assert client.get("/report-jobs/00000000-0000-0000-0000-000000000001").status_code == 404
