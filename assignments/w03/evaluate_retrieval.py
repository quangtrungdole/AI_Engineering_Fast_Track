"""Compute project-scoped Recall@K against the Week 3 labeled queries.

Usage: python assignments/w03/evaluate_retrieval.py [top_k]
"""
from __future__ import annotations

import csv
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.services.vector_store import search


# Define the labeled evaluation cases.
GOLD = ROOT / "data/evaluation/retrieval_gold.json"
RESULTS = ROOT / "assignments/w03/results/evaluation_report.csv"


def main() -> None:
    # Read an optional Recall@K cutoff; default to the assignment's Recall@5.
    top_k = int(sys.argv[1]) if len(sys.argv) == 2 else 5
    if not 1 <= top_k <= 50:
        sys.exit("top_k must be between 1 and 50")

    # Load the 20 labeled queries used to calculate Recall@K.
    cases = json.loads(GOLD.read_text(encoding="utf-8"))
    hits = 0
    report_rows = []
    for case in cases:
        # Search only inside the labeled case's project scope.
        result_ids = {
            result.doc_id
            for result in search(case["question"], case["project_id"], top_k=top_k)
        }
        # Count a hit when any expected document occurs in the top-K results.
        hit = bool(result_ids.intersection(case["relevant_doc_ids"]))
        hits += hit
        # Show the input and retrieved document IDs for a quick evaluation overview.
        expected_ids = ", ".join(case["relevant_doc_ids"])
        retrieved_ids = ", ".join(sorted(result_ids)) or "(none)"
        outcome = "HIT" if hit else "MISS"
        report_rows.append(
            {
                "query_id": case["query_id"],
                "project_id": case["project_id"],
                "question": case["question"],
                "expected_doc_ids": "; ".join(case["relevant_doc_ids"]),
                "retrieved_doc_ids": "; ".join(sorted(result_ids)),
                "hit": hit,
            }
        )
        print(
            f"{case['query_id']} | project={case['project_id']} | {outcome}\n"
            f"  question: {case['question']}\n"
            f"  expected: {expected_ids}\n"
            f"  retrieved: {retrieved_ids}"
        )

    # Report the aggregate Recall@K score.
    print(f"Recall@{top_k}: {hits}/{len(cases)} = {hits / len(cases):.1%}")

    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    with RESULTS.open("w", encoding="utf-8", newline="") as report_file:
        writer = csv.DictWriter(report_file, fieldnames=report_rows[0].keys())
        writer.writeheader()
        writer.writerows(report_rows)
    print(f"CSV report: {RESULTS}")


if __name__ == "__main__":
    main()
