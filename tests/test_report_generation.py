import asyncio
import uuid
from unittest.mock import AsyncMock, patch

from app.services.auth import User
from app.services import report_generation
from app.services.report_generation import generate_report, resolve_pending_report


class CacheCursor:
    def __init__(self, row=None):
        self.row = row
        self.calls = []

    def execute(self, query, params=None):
        self.calls.append((query, params))

    def fetchone(self):
        row, self.row = self.row, None
        return row

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class CacheConnection:
    def __init__(self, row=None):
        self.cursor_value = CacheCursor(row)

    def cursor(self):
        return self.cursor_value

    def commit(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


def test_oversized_request_is_refused_before_evidence_or_cache_access():
    user = User(7, "ALPHA", "ALPHA", False)
    session_id = uuid.uuid4()
    with patch("app.services.report_generation._get_cached") as get_cached, patch(
        "app.services.report_generation._collect_evidence", new_callable=AsyncMock
    ) as collect_evidence, patch("app.agent_logging.log_workflow_step"):
        result = asyncio.run(generate_report(
            user, project_id="ALPHA", session_id=session_id,
            request="x" * 12_001, title="project_ALPHA_report",
        ))

    assert result["status"] == "input_too_large"
    assert "shorten" in result["message"]
    get_cached.assert_not_called()
    collect_evidence.assert_not_awaited()


def test_stop_choice_discards_only_the_current_session_pending_report():
    user = User(7, "ALPHA", "ALPHA", False)
    session_id = uuid.uuid4()
    connection = CacheConnection({"pending": "data"})
    with patch("app.services.report_generation._connect", return_value=connection):
        result = resolve_pending_report(user, project_id="ALPHA", session_id=session_id, compress=False)

    select_query, select_params = connection.cursor_value.calls[0]
    delete_query, delete_params = connection.cursor_value.calls[1]
    assert result["status"] == "stopped"
    assert select_params[0] == report_generation._cache_key("ALPHA", f"pending:{user.id}:{session_id}")
    assert "DELETE FROM workflow_cache" in delete_query
    assert delete_params == select_params


def test_compression_creates_report_only_when_compacted_payload_is_within_cap():
    user = User(7, "ALPHA", "ALPHA", False)
    session_id = uuid.uuid4()
    pending = {"request": "weekly report", "title": "project_ALPHA_report", "sprint_id": None,
               "evidence": {"content": {"document_summary": "evidence", "jira_issues": [],
                                          "missing_evidence": [], "uncertainty": None},
                            "references": [{"type": "document", "doc_id": "DOC-1"}],
                            "conflicts": [], "complete": True}}
    connection = CacheConnection((pending,))
    usage = type("Usage", (), {"model": "gpt-test", "input_tokens": 10,
                               "output_tokens": 5, "price": 0.01})()
    draft = {"progress": "Evidence-based summary", "completed_work": [], "blockers": [],
             "risks": [], "next_steps": [], "sources": ["DOC-1"], "uncertain_facts": []}
    result_from_llm = type("Result", (), {
        "output": type("Output", (), {"model_dump": lambda self: draft})(), "usage": usage,
    })()
    with patch("app.services.report_generation._connect", return_value=connection), patch(
        "app.services.llm.get_llm_service"
    ) as get_llm, patch("app.services.report_generation.report_service.create_report", return_value=91) as create:
        get_llm.return_value.generate_structured.return_value = result_from_llm
        result = resolve_pending_report(user, project_id="ALPHA", session_id=session_id, compress=True)

    assert result["status"] == "completed"
    assert result["report_id"] == 91
    assert create.call_args.kwargs["references"] == [{"type": "document", "doc_id": "DOC-1"}]
    assert create.call_args.kwargs["content"]["evidence_compressed"] is True
    assert len(connection.cursor_value.calls) == 3


def test_evidence_beyond_compression_bound_fails_without_an_llm_call():
    user = User(7, "ALPHA", "ALPHA", False)
    session_id = uuid.uuid4()
    pending = {"request": "weekly report", "title": "project_ALPHA_report", "sprint_id": None,
               "evidence": {"content": {"document_summary": "x" * 120_001},
                            "references": [], "conflicts": [], "complete": False}}
    connection = CacheConnection((pending,))
    with patch("app.services.report_generation._connect", return_value=connection), patch(
        "app.services.llm.get_llm_service"
    ) as get_llm:
        result = resolve_pending_report(user, project_id="ALPHA", session_id=session_id, compress=True)

    assert result["status"] == "payload_too_large"
    assert "narrow" in result["message"]
    get_llm.assert_not_called()