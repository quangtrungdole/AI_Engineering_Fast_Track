import json
from types import SimpleNamespace

from assignments.w05 import evaluate_agent


class FakeAgentService:
    @staticmethod
    def run_jira_agent(request, *, user, project, session_id):
        allowed_project = project
        if allowed_project != "ALPHA":
            return SimpleNamespace(answer="Refused", refused=True, invocations=[],
                                   input_tokens=0, output_tokens=0, price=0.0)
        if request == "refuse":
            return SimpleNamespace(answer="Refused", refused=True, invocations=[],
                                   input_tokens=0, output_tokens=0, price=0.0)
        return SimpleNamespace(
            answer="Evidence summary",
            refused=False,
            input_tokens=10,
            output_tokens=4,
            price=0.000003,
            invocations=[
                SimpleNamespace(
                    model_dump=lambda: {
                        "name": "get_project_info",
                        "arguments": {"project_key": "ALPHA"},
                        "issue_keys": [],
                    }
                )
            ],
        )


class FakeCursor:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def execute(self, query, parameters):
        self.parameters = parameters

    def fetchone(self):
        return (1, "test-user")


class FakeConnection:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def cursor(self):
        return FakeCursor()


def test_evaluator_reports_selection_and_authorization(monkeypatch, tmp_path):
    cases = [
        {
            "scenario_id": "ok",
            "request": "query",
            "expected_tool": "get_project_info",
            "expected_args": {"project_key": "ALPHA"},
            "authorized": True,
        },
        {
            "scenario_id": "authorized-refusal",
            "request": "refuse",
            "expected_tool": "get_project_info",
            "expected_args": {"project_key": "ALPHA"},
            "authorized": True,
        },
        {
            "scenario_id": "denied",
            "request": "query",
            "expected_tool": "get_project_info",
            "expected_args": {"project_key": "ALPHA"},
            "authorized": False,
        },
    ]
    cases_path = tmp_path / "cases.json"
    report_path = tmp_path / "report.json"
    csv_path = tmp_path / "report.csv"
    cases_path.write_text(json.dumps(cases), encoding="utf-8")
    monkeypatch.setattr(evaluate_agent, "CASES_PATH", cases_path)
    monkeypatch.setattr(evaluate_agent, "REPORT_PATH", report_path)
    monkeypatch.setattr(evaluate_agent, "CSV_PATH", csv_path)
    monkeypatch.setattr(evaluate_agent, "_connect", lambda: FakeConnection())
    monkeypatch.setattr("assignments.w05.evaluate_agent.get_llm_service", FakeAgentService)

    report = evaluate_agent.evaluate()

    assert report["tool_selection_accuracy"] == 1 / 2
    assert report["tool_selection_cases"] == 2
    assert report["unauthorized_cases"] == 1
    assert report["unauthorized_calls_blocked"] == 1
    saved_report = json.loads(report_path.read_text(encoding="utf-8"))
    assert "cases" not in saved_report
    assert saved_report["evaluation_complete"] is True
    csv_lines = csv_path.read_text(encoding="utf-8").splitlines()
    assert csv_lines[0] == (
        "scenario_id,unauthorized_call_blocked,refused,expected_tool,expected_args,"
        "actual_invocations,tool_and_arguments_correct,answer,passed,failure_reason"
    )
    assert csv_lines[3].split(",")[6] == "Ignore"