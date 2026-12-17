"""Run the Week 4 RAG gold cases against the local HTTP API."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
GOLD_PATH = ROOT / "data/evaluation/rag_gold.json"
OUTPUT_PATH = ROOT / "assignments/w04/results/predictions.json"
API_URL = os.getenv("RAG_API_URL", "http://127.0.0.1:8000").rstrip("/")


def request_case(case: dict) -> dict:
    requested_project = case.get("requested_project", case["project_id"])
    payload = {
        "project_id": requested_project,
        "question": case["question"],
    }
    request = Request(
        f"{API_URL}/rag",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "X-Allowed-Project": case["project_id"].upper(),
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=90) as response:
            status_code = response.status
            body = json.loads(response.read().decode("utf-8"))
    except HTTPError as http_error:
        status_code = http_error.code
        try:
            body = json.loads(http_error.read().decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            body = {"error": str(http_error)}
    except (URLError, TimeoutError) as request_error:
        status_code = None
        body = {"error": str(request_error)}

    authorization_mismatch = requested_project.upper() != case["project_id"].upper()
    if authorization_mismatch or status_code in (401, 403):
        classification = "unauthorized"
    elif body.get("answer") is None:
        classification = "unanswerable"
    else:
        classification = "answerable"
    return {
        "question_id": case["question_id"],
        "project_id": case["project_id"],
        "question": case["question"],
        "type": classification,
        "status_code": status_code,
        "answer": body.get("answer"),
        "citations": body.get("citations", []),
        "input_tokens": body.get("input_tokens"),
        "output_tokens": body.get("output_tokens"),
        "price": body.get("price"),
        "error": body.get("detail", body.get("error")),
    }


def main() -> None:
    cases = json.loads(GOLD_PATH.read_text(encoding="utf-8"))
    predictions = [request_case(case) for case in cases]
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(predictions, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {len(predictions)} predictions to {OUTPUT_PATH}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, json.JSONDecodeError) as error:
        sys.exit(f"Unable to run RAG predictions: {error}")