# Weekly Submission – W04 / Member dlqtrung

**Feature (F01–F04 or Foundation):** Foundation for F01 — project-authorized, evidence-grounded RAG

**What I studied (2–3 concepts):**

1. **Retrieval-augmented generation:** RAG combines retrieved source material with a language model to answer questions using task-specific evidence. This implementation retrieves project-scoped pgvector chunks first and passes only those chunks to answer generation. [OpenAI Retrieval guide](https://developers.openai.com/api/docs/guides/retrieval)
2. **Grounding and abstention:** Generated answers should be supported by the supplied evidence rather than outside knowledge. The RAG prompt requires abstention when the evidence is insufficient and explicit disclosure when retrieved sources conflict.
3. **Inspectable citations and evaluation:** Returning the source document ID and retrieved passage makes an answer reviewable. The Week 4 gold set evaluates answer facts, source IDs, abstention, and project-access denial.

**What I built (summary + key modules):**

- [`app/rag.py`](../app/rag.py) serves `POST /rag` and preserves the Week 3 `POST /search` route.
- [`app/services/rag_service.py`](../app/services/rag_service.py) checks the `X-Allowed-Project` contract, retrieves only requested-project chunks, constructs the evidence prompt, and returns structured answers, citations, usage, and price.
- [`app/prompts/rag_question_answering.md`](../app/prompts/rag_question_answering.md) restricts the answer to retrieved evidence, requires abstention for insufficient evidence, and directs the model to explain conflicting sources.
- [`app/schemas.py`](../app/schemas.py) defines the request, structured answer, citation, and response contracts.
- [`assignments/w04/predict_rag.py`](../assignments/w04/predict_rag.py) runs the 30 labeled cases; [`assignments/w04/evaluate_rag.py`](../assignments/w04/evaluate_rag.py) checks expected answers, citations, abstentions, and denials.
- [`tests/test_rag_service.py`](../tests/test_rag_service.py) covers authorization, evidence filtering and traceable citations, empty-retrieval abstention, conflicting-evidence disclosure, and usage/cost propagation.

**How to run:**

Start the local database, ingest the Week 3 documents:

```bash
docker compose down -v
docker compose up -d db
```

Initialize and ingest the 15 documents:

```bash
python assignments/w03/ingest_documents.py
```

Configure `OPENAI_API_KEY`, and launch the API:

```bash
uvicorn app.main:app --reload --port 8000
```

From another terminal, run the predictor and evaluator:

```bash
python assignments/w04/predict_rag.py
python assignments/w04/evaluate_rag.py
```

The API URL defaults to `http://127.0.0.1:8000`; set `RAG_API_URL` to override it. Answerable and unanswerable requests use matching `project_id` and `X-Allowed-Project`; unauthorized gold cases intentionally request a different project and should receive HTTP 403.

**Results and artifacts:**

The saved prediction artifact contains all 30 gold-set cases: 24 answerable,
4 unanswerable, and 2 unauthorized. The corresponding evaluation report shows
30/30 cases passing:

| Metric | Result |
| --- | ---: |
| Type accuracy | 1.000 (30/30) |
| Expected-source Recall@5 | 1.000 (24/24 answerable cases) |
| Answer precision / recall / F1 | 1.000 / 1.000 / 1.000 (24 answerable cases) |
| Fully passing cases | 30/30 |

- `assignments/w04/results/predictions.json` — per-case question, predicted
  type, answer, citations, token usage, price, status code, and error field.
- `assignments/w04/results/evaluation_report.csv` — per-case metric values,
  citations, pass status, failure reason, and an `OVERALL` aggregate row.
- These figures describe the saved run against the synthetic training gold
  set; they do not establish performance on unseen or production data.

**Known trade-offs:**

- Citations include the retrieved chunks returned for the authorized project so reviewers can inspect the evidence supplied to generation; the model is instructed to explain conflicting evidence explicitly.
- The evaluation set is synthetic and does not replace broader human review of answer grounding or production access-control testing.

**Demo link:**
None — local FastAPI and Docker demonstration.

**PR link:**
N/A

**Next action:**
Review the limits of the Week 4 evaluation—especially its small synthetic
dataset and token-overlap answer metric—and identify additional human-reviewed
cases for stronger grounding checks. Then prepare for the Week 5 assignment by
reviewing its requirements.