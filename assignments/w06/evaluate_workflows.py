"""Evaluate W06 workflow runner results and write JSON/CSV summaries."""

import csv
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RESULTS_PATH = ROOT / "results/workflow_run.json"
SUMMARY_PATH = ROOT / "results/evaluation_report.json"
CSV_PATH = ROOT / "results/evaluation_details.csv"
EXPECTED_IDS = [*(f"W06-{number:02d}" for number in range(1, 11)),
                "W06-F01", "W06-F02", "W06-F03"]


def readable_actual(value: str) -> str:
    descriptions = {
        "200": "request succeeded",
        "201": "resource created successfully",
        "204": "action completed successfully",
        "400": "request rejected as invalid",
        "401": "authentication required",
        "403": "access denied by project/role authorization",
        "404": "requested resource not found",
        "409": "action blocked by a workflow/session guard",
        "422": "request rejected by validation",
        "500": "system operation failed safely",
        "503": "source/service unavailable",
    }
    def describe(match: re.Match[str]) -> str:
        label, code = match.group(1), match.group(2)
        meaning = descriptions.get(code, f"HTTP response {code}")
        return f"{label}={meaning}"

    return re.sub(r"([A-Za-z_]+)\s*=\s*(\d{3})\b", describe, value)


def evaluate() -> dict:
    results = json.loads(RESULTS_PATH.read_text(encoding="utf-8"))
    by_id = {item["scenario_id"]: item for item in results}
    case_rows = []
    for scenario_id in EXPECTED_IDS:
        result = by_id.get(scenario_id)
        steps = result.get("validation_steps", []) if result else []
        passed = bool(result and result.get("passed") is True and result.get("error") is None
                      and steps and all(step.get("passed") is True for step in steps))
        case_rows.append({
            "scenario_id": scenario_id,
            "short_scenario": result.get("short_scenario", "") if result else "",
            "expected": result.get("expected", "Scenario result is missing") if result else "Scenario result is missing",
            "actual": readable_actual(str(result.get("actual", "No result"))) if result else "No result",
            "passed": passed,
            "error": result.get("error") if result else "missing scenario result",
            "validation_inputs": json.dumps([{"step": step.get("step"), "input": step.get("input")}
                                             for step in steps], ensure_ascii=False),
            "validation_outputs": json.dumps([{"step": step.get("step"), "output": step.get("output"),
                                               "passed": step.get("passed")}
                                              for step in steps], ensure_ascii=False),
            "validation_steps": json.dumps(steps, ensure_ascii=False),
        })
    unexpected = sorted(set(by_id) - set(EXPECTED_IDS))
    report = {
        "total_cases": len(EXPECTED_IDS),
        "completed_cases": sum(item["scenario_id"] in by_id for item in case_rows),
        "passed_cases": sum(item["passed"] for item in case_rows),
        "failed_validation_steps": sum(
            1 for result in by_id.values()
            for step in result.get("validation_steps", []) if step.get("passed") is not True
        ),
        "pass_rate": sum(item["passed"] for item in case_rows) / len(EXPECTED_IDS),
        "evaluation_complete": len(by_id) == len(EXPECTED_IDS) and not unexpected,
        "unexpected_scenario_ids": unexpected,
        "all_injected_failures_terminated": all(
            (by_id.get(case, {}).get("elapsed_seconds", float("inf")) < 120)
            for case in ("W06-F01", "W06-F02", "W06-F03")
        ),
    }
    SUMMARY_PATH.parent.mkdir(parents=True, exist_ok=True)
    SUMMARY_PATH.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    with CSV_PATH.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=["scenario_id", "short_scenario", "expected", "actual",
                                                    "validation_inputs", "validation_outputs", "validation_steps",
                                                    "passed", "error"])
        writer.writeheader()
        writer.writerows(case_rows)
    print(json.dumps(report, indent=2))
    print(f"Detailed report: {CSV_PATH}")
    return report


if __name__ == "__main__":
    evaluate()