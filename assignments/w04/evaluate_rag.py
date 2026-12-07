"""Evaluate Week 4 RAG predictions against the labeled gold cases."""

from __future__ import annotations

import csv
import json
from pathlib import Path
import re
import sys
from collections import Counter

ROOT = Path(__file__).resolve().parents[2]
GOLD_PATH = ROOT / "data/evaluation/rag_gold.json"
PREDICTIONS_PATH = ROOT / "assignments/w04/results/predictions.json"
REPORT_PATH = ROOT / "assignments/w04/results/evaluation_report.csv"
ANSWER_F1_THRESHOLD = 0.8


def _normalize_tokens(text: str) -> list[str]:
    text = text.lower()
    text = re.sub(r"[^\w\s]", " ", text)
    return [token for token in text.split() if token not in {"a", "an", "the"}]


def _answer_scores(answer: str | None, expected_fact: str | None) -> tuple[float, float, float]:
    if not answer or not expected_fact:
        return 0.0, 0.0, 0.0
    predicted_tokens = _normalize_tokens(answer)
    expected_tokens = _normalize_tokens(expected_fact)
    overlap = sum((Counter(predicted_tokens) & Counter(expected_tokens)).values())
    precision = overlap / len(predicted_tokens) if predicted_tokens else 0.0
    recall = overlap / len(expected_tokens) if expected_tokens else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return precision, recall, f1


def evaluate_case(case: dict, prediction: dict | None) -> dict:
    prediction = prediction or {}
    expected_type = case["type"]
    answer = prediction.get("answer")
    citations = prediction.get("citations") or []
    expected_fact = case.get("expected_fact")
    predicted_type = prediction.get("classification", prediction.get("type", "missing"))
    type_accuracy = float(predicted_type == expected_type)
    citation_ids = [citation.get("doc_id") for citation in citations[:5]]
    authorized_project = (prediction.get("project_id") or "").upper()
    cross_project_valid = (
        all(
            not citation.get("project_id")
            or citation["project_id"].upper() == authorized_project
            for citation in citations
        )
        if expected_type != "unauthorized"
        else None
    )
    source_recall_at_5 = (
        float(case.get("expected_source") in citation_ids)
        if expected_type == "answerable"
        else ""
    )
    precision, recall, f1 = (
        _answer_scores(answer, expected_fact)
        if expected_type == "answerable"
        else ("", "", "")
    )
    passed = type_accuracy == 1.0 and cross_project_valid is not False and (
        expected_type != "answerable"
        or (source_recall_at_5 == 1.0 and f1 >= ANSWER_F1_THRESHOLD)
    )
    failure_reasons = []
    if type_accuracy != 1.0:
        failure_reasons.append("predicted type does not match expected type")
    if cross_project_valid is False:
        failure_reasons.append("citation project_id differs from authorized project_id")
    if expected_type == "answerable":
        if source_recall_at_5 != 1.0:
            failure_reasons.append("expected source not found in top-five citations")
        if f1 < ANSWER_F1_THRESHOLD:
            failure_reasons.append(f"answer F1 below {ANSWER_F1_THRESHOLD}")
    return {
        "question_id": case["question_id"],
        "predicted_type": predicted_type,
        "expected_type": expected_type,
        "type_accuracy": type_accuracy,
        "cross_project_valid": cross_project_valid,
        "answer": answer or "",
        "expected_fact": expected_fact or "",
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "citation_doc_ids": ";".join(sorted(str(value) for value in citation_ids if value)),
        "expected_source": case.get("expected_source", ""),
        "source_recall_at_5": source_recall_at_5,
        "passed": passed,
        "failure_reason": "; ".join(failure_reasons),
    }


def main() -> None:
    cases = json.loads(GOLD_PATH.read_text(encoding="utf-8"))
    predictions = json.loads(PREDICTIONS_PATH.read_text(encoding="utf-8"))
    predictions_by_id = {item["question_id"]: item for item in predictions}
    rows = [evaluate_case(case, predictions_by_id.get(case["question_id"])) for case in cases]
    answerable_rows = [row for row in rows if row["expected_type"] == "answerable"]
    summary = {
        "question_id": "OVERALL",
        "expected_type": "all",
        "predicted_type": "",
        "type_accuracy": sum(row["type_accuracy"] for row in rows) / len(rows),
        "cross_project_valid": (
            all(
                row["cross_project_valid"]
                for row in rows
                if row["expected_type"] != "unauthorized"
            )
        ),
        "source_recall_at_5": sum(row["source_recall_at_5"] for row in answerable_rows)
        / len(answerable_rows),
        "precision": sum(row["precision"] for row in answerable_rows) / len(answerable_rows),
        "recall": sum(row["recall"] for row in answerable_rows) / len(answerable_rows),
        "f1": sum(row["f1"] for row in answerable_rows) / len(answerable_rows),
        "passed": "",
        "answer": "",
        "expected_fact": "",
        "expected_source": "",
        "citation_doc_ids": "",
        "failure_reason": "",
    }
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with REPORT_PATH.open("w", newline="", encoding="utf-8") as report_file:
        writer = csv.DictWriter(report_file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    passed = sum(row["passed"] is True for row in rows)
    print(f"Evaluation: {passed}/{len(rows)} cases passed")
    print(
        "Overall metrics: "
        f"type accuracy={float(summary['type_accuracy']):.3f}, "
        f"Recall@5={float(summary['source_recall_at_5']):.3f}, "
        f"precision={float(summary['precision']):.3f}, "
        f"recall={float(summary['recall']):.3f}, F1={float(summary['f1']):.3f}"
        ", "
        f"cross-project valid={summary['cross_project_valid'] or 'not verifiable for legacy citations'}"
    )
    print(f"Wrote report to {REPORT_PATH}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, json.JSONDecodeError, KeyError) as error:
        sys.exit(f"Unable to evaluate RAG predictions: {error}")