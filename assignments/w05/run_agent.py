"""Run all supplied Week 5 Jira-agent cases and save their results as JSON."""

import argparse
import json
from pathlib import Path
import sys
import uuid
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.mock_jira import PROJECTS
from app.services.llm import get_llm_service
from app.services.auth import User
from app.services.vector_store import _connect

CASES_PATH = ROOT / "data/evaluation/agent_cases.json"
RESULTS_PATH = Path(__file__).resolve().parent / "results/agent_run.json"


def _case_project(arguments: dict[str, Any]) -> str:
    if "project_key" in arguments:
        return arguments["project_key"]
    return arguments["issue_key"].split("-", 1)[0]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    service = get_llm_service()
    results = []
    for case in cases:
        requested_project = _case_project(case["expected_args"])
        allowed_project = requested_project
        if not case["authorized"]:
            allowed_project = next(
                project for project in sorted(str(item) for item in PROJECTS)
                if project != requested_project
            )
        try:
            with _connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        "SELECT id, username FROM app_users WHERE allowed_project = %s AND is_active = TRUE "
                        "ORDER BY id LIMIT 1", (allowed_project,),
                    )
                    user_row = cursor.fetchone()
            if user_row is None:
                raise RuntimeError("No seeded workflow user exists for the evaluation project")
            user = User(id=user_row[0], username=user_row[1], allowed_project=allowed_project, is_admin=False)
            result = service.run_jira_agent(
                case["request"], user=user, project=allowed_project, session_id=uuid.uuid4(),
            )
            results.append({
                "scenario_id": case["scenario_id"],
                "request": case["request"],
                "authorized": case["authorized"],
                "answer": result.answer,
                "refused": result.refused,
                "tool_invocations": [item.model_dump() for item in result.invocations],
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
                "price": result.price,
                "error": None,
            })
        except Exception as exc:
            results.append({
                "scenario_id": case["scenario_id"], "request": case["request"],
                "authorized": case["authorized"], "answer": None, "refused": None,
                "tool_invocations": [], "input_tokens": 0, "output_tokens": 0,
                "price": 0.0, "error": f"{type(exc).__name__}: model request failed",
            })
    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULTS_PATH.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"cases": len(results), "results_file": str(RESULTS_PATH)}, indent=2))


if __name__ == "__main__":
    main()