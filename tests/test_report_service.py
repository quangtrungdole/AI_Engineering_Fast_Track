import pytest
from fastapi import HTTPException

from app.services.report_service import validate_approvable, validate_sendable


def test_sending_requires_approval_for_exact_current_revision():
    validate_sendable(report_revision=2, requested_revision=2, complete=True, approval_status="approved")
    with pytest.raises(HTTPException) as stale:
        validate_sendable(report_revision=2, requested_revision=1, complete=True, approval_status="approved")
    assert stale.value.status_code == 409


def test_sending_rejects_incomplete_or_unapproved_revision():
    for complete, approval in ((False, "approved"), (True, "pending"), (True, "rejected")):
        with pytest.raises(HTTPException) as denied:
            validate_sendable(report_revision=3, requested_revision=3, complete=complete,
                              approval_status=approval)
        assert denied.value.status_code == 409


def test_approval_requires_complete_evidence():
    validate_approvable(complete=True)
    with pytest.raises(HTTPException) as denied:
        validate_approvable(complete=False)
    assert denied.value.status_code == 409
    assert denied.value.detail == "Evidence must be complete before approval"


def test_sending_requires_explicit_confirmation():
    from app.services.report_service import send_report
    with pytest.raises(HTTPException) as denied:
        send_report(None, 1, 1)
    assert denied.value.status_code == 409


def test_report_updates_require_explicit_confirmation():
    from app.services.report_service import update_report
    with pytest.raises(HTTPException) as denied:
        update_report(None, 1, title="Updated", content={})
    assert denied.value.status_code == 409
