# AI Engineering Fast-Track V12 – Member Starter Kit

Companion to `TMA_AI_Engineering_Fast_Track_Member_Package_v12_Self_Learning_Ready.pptx`.
This kit provides **real synthetic fixtures and reusable local tools**; it intentionally does **not** include completed assignment solutions.

## Quick start (macOS / Linux / Windows PowerShell equivalent)
1. Install **Python 3.11+**, Git and Docker; use an isolated training environment.
2. `python -m venv .venv` then activate the environment.
3. `pip install -r requirements.txt`.
4. `python scripts/smoke_test.py` — expected output ends with **PASS**.
5. `pytest -q tests/test_mock_jira.py` — expected **3 passed**.
6. `uvicorn app.mock_jira:app --reload --port 8001`; visit `http://127.0.0.1:8001/docs`.
7. Example read-only call: `curl -H 'X-Allowed-Project: ALPHA' http://127.0.0.1:8001/projects/ALPHA/sprints/12/issues`.
8. For W3, run `docker compose up -d db` and use pgvector. Your implementation should add the ingestion pipeline.

To run all tests in the `tests/` folder:

```bash
./scripts/run_tests.sh
```

The script uses `.venv/bin/python` when available. Additional pytest arguments
can be passed through, for example `./scripts/run_tests.sh -x`.

## OpenAI service helpers

Copy `.env.example` to `.env` and set `OPENAI_API_KEY`. The `.env` file is
ignored by Git. `OPENAI_MODEL` defaults to `gpt-5.6-luna`; the command wrappers
can override the model with `--model`.

Use `scripts/openai_service_cli.py` to test each input style:

```bash
python scripts/openai_service_cli.py text "Summarize the project risks."
python scripts/openai_service_cli.py file data/documents/PM-02_gamma_risk_register.txt
python scripts/openai_service_cli.py messages '[{"role":"developer","content":"Answer briefly."},{"role":"user","content":"What is the release risk?"}]'
```

Override the model when needed:

```bash
python scripts/openai_service_cli.py text "Explain the risk." --model gpt-5.6-luna
```

The underlying helpers are in `app/services/openai_service.py` and support UTF-8 `.md`
and `.txt` files.

## Set up the pgvector database

Complete this setup before using the Search API. To start with a clean local
training database, reset its Docker volume and start the database. This deletes
any data stored in that local volume:

```bash
docker compose down -v
docker compose up -d db
```

Initialize the schema and ingest the 15 fixture documents:

```bash
python assignments/w03/ingest_documents.py
```

## Main API

The main API runs on port `8000` and contains APIs developed for the AI Engineering Fast Track assignments.

### Meeting analysis API

Set `OPENAI_API_KEY` in `.env` and start the application:

```bash
uvicorn app.main:app --reload --port 8000
```

Send meeting notes to `POST /analyze-meeting` as JSON:

```bash
curl -X POST http://127.0.0.1:8000/analyze-meeting \
  -H 'content-type: application/json' \
  -d '{"meeting_text":"Meeting Date: 2026-11-23\nJordan will review the deployment plan by November 25, 2026."}'
```

The response contains a summary, explicit decisions, and assigned actions. An
action's `owner` or `due_date` is `null` when that value is missing or cannot be
determined from the notes; resolved dates use `YYYY-MM-DD`. The API validates the
request and returns an error response rather than malformed model output when
analysis fails. Interactive API documentation is available at
`http://127.0.0.1:8000/docs`.

### Search API

The search endpoint returns relevant evidence chunks from the requested project.

#### Run the search API

Start the main API as shown above after the database has been set up and ingested.

Send a project-scoped request to `POST /search`:

```bash
curl -X POST http://127.0.0.1:8000/search \
  -H 'Content-Type: application/json' \
  -H 'X-Allowed-Project: ALPHA' \
  -d '{"query":"What is the Alpha UAT sign-off date?", "project_id":"ALPHA"}'
```

The `X-Allowed-Project` header must match `project_id`; the API rejects requests
for a different project. Results contain matching document chunks and their
source metadata.

#### RAG API

```bash
curl -X POST http://127.0.0.1:8000/rag \
  -H 'Content-Type: application/json' \
  -H 'X-Allowed-Project: ALPHA' \
  -d '{"project_id":"ALPHA","question":"What is the UAT sign-off date?"}'
```

The caller must send `X-Allowed-Project` matching the uppercase `project_id`.
`top_k` defaults to 5 and must be between 1 and 50. The response contains `answer` (or `null` when the evidence is
insufficient), `citations` with document ID/source path/chunk text.

### Jira Agent API

The Jira agent uses the synthetic Jira fixture and supports read-only requests
only. Start the main API as shown above, set `OPENAI_API_KEY`, and send a
project-scoped request to `POST /jira-agent`:

```bash
curl -X POST http://127.0.0.1:8000/jira-agent \
  -H 'Content-Type: application/json' \
  -H 'X-Allowed-Project: ALPHA' \
  -d '{"request":"Show me the details for ALPHA-103"}'
```

The `X-Allowed-Project` header is required and must authorize the project
mentioned in the request; cross-project requests and write requests are refused
before any Jira tool runs. The JSON response includes the answer, refusal
status, tool invocation audit records, input/output token counts, and estimated
price. Only `get_project_info`, `get_sprint_issues`, and `get_issue_details`
are available. This fixture authorization header is a training control, not
production authentication.

### Resource map
- `data/documents/`: 15 synthetic documents plus manifest (5 requirements, 5 technical, 5 PM)
- `data/jira/issues.json`: 30 sample issue records for Projects ALPHA/BETA/GAMMA
- `data/evaluation/`: 20 labeled issue cases, 20 retrieval queries, 30 RAG cases, 20 agent scenarios, 10 security cases
- `app/mock_jira.py`: working read-only mock Jira API for W5 onward
- `app/tools/jira_tools.py`: typed, project-authorized read-only Jira tools and local overdue/blocker calculations
- `app/prompts/jira_agent.md`: evidence-grounded instructions for the Jira agent
- `app/rag.py`: RAG routes and the project-authorized `/jira-agent` API
- `assignments/w05/`: 20-case agent runner, evaluator with JSON/CSV reports, and usage instructions
- `app/services/openai_service.py`: OpenAI Responses API service helpers
- `scripts/openai_service_cli.py`: command-line wrappers for testing OpenAI service inputs
- `scripts/evaluate_issue_classifier.py`: scoring harness; supply CSV with headers `issue_id,predicted_category,predicted_priority`
- `evidence/weekly_pr_template.md`: required PR/evidence structure
- `assignments/`: weekly handoff instructions; slide deck contains full requirements and PASS criteria

## Safety and limitations
- **TRAINING FIXTURES ONLY.** Do not copy real customer data into model APIs without written approval.
- Mock authorization via `X-Allowed-Project` is **not suitable for production**. Replace with identity, authentication and server-side authorization in W7.
- The W5 agent uses synthetic Jira records only, has no write tools, and refuses cross-project requests before tool execution; its local project authorization is a training control, not production authentication.
- Jira-agent API responses include input/output token counts and estimated model price; orchestration and tool handoffs are logged to `logs/agent_log.txt` with the agent name prefix.
- LLM responses are nondeterministic; test using consistent model configuration, recorded prompt versions and human-reviewed evaluations.
- Hidden mentor assessment fixtures must remain **separate from this member-facing kit**.
- The `requirements.txt` pins broad compatible release families; AI Lead should lock tested versions before program rollout.
- No company-specific Git URL, API credentials, staging URLs or mentor contacts are invented. AI Lead must fill those in during kickoff.
