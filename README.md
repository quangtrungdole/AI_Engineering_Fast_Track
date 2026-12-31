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

Choose which test suite to run with `unit`, `integration`, or `all`:

```bash
./scripts/run_tests.sh unit
./scripts/run_tests.sh integration
./scripts/run_tests.sh all
```

Integration tests require the PostgreSQL/pgvector database and sentence-transformer
model; start the database with `docker compose up -d --wait db` first. The
`integration` and `all` modes enable the integration-test gate automatically.
Integration tests live in `tests/integration_tests/`, use real database and
embedding/retrieval operations, and mock LLM generation for deterministic API
coverage. See [`assignments/w07/README.md`](assignments/w07/README.md) for
database setup and live security-evaluation instructions. The staging workflow
requires a configured self-hosted runner and persistent Python environment; follow
[`docs/self-hosted-runner.md`](docs/self-hosted-runner.md) before dispatching it.
`.github/workflows/pr-validation.yml` runs when a pull request targeting `main` is
opened, updated with a push, or reopened. It runs lint/static analysis, unit tests,
and PostgreSQL/pgvector integration tests (no Safety evaluation). To block merging
until these checks pass, configure the repository's `main` branch protection or
ruleset to require **Pull Request Validation / validate**; workflow YAML cannot
enable that repository setting by itself. Staging deployment is handled separately
by `.github/workflows/staging-deploy.yml`: run it manually from the Actions tab.
The **Run workflow** branch selector chooses the workflow-code branch; set the
separate `deploy_branch` input to choose the application branch to deploy. It
deploys to local Compose staging on the self-hosted runner; see
[`docs/self-hosted-runner.md`](docs/self-hosted-runner.md) for prerequisites and
instructions.
The script uses `.venv/bin/python` when available. Additional pytest arguments
can be passed after the mode, for example `./scripts/run_tests.sh unit -x`.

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
python -m app.initializers.setup_rag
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

### Report workflow

Copy `.env.example` to `.env`, configure `DATABASE_URL`, `OPENAI_API_KEY`, and a strong `AUTH_TOKEN_SECRET`, then start PostgreSQL, apply migrations, initialize RAG data, and bootstrap workflow users:

```bash
docker compose up -d db
.venv/bin/python -m app.initializers.setup_rag
.venv/bin/python -m app.initializers.setup_workflow
.venv/bin/uvicorn app.main:app --reload --port 8000
```

The chat is the main page at `/` (also `/view/chat.html`); report, user-management, and usage interfaces are at `/view/reports.html`, `/view/users.html`, and `/view/usage.html`. `/ui/...` remains a compatibility alias. Login persists across navigation and logout is available in the UI. `POST /auth/token` issues a one-hour bearer token. The seeded `ALPHA`, `BETA`, and `GAMMA` users each have one project; `admin` has full access. Their initial password is `123456789x@X`; change it before shared use. Chat displays the allowed project and supports ordinary conversation, project-scoped document/Jira questions, synchronous report generation, and sending a current approved report to the mock destination. The `Assistant Agent` is implemented in `OpenAIService`, uses bounded function calling (maximum 20 orchestration turns), and reports the selected model in chat-turn and usage records. Each request includes up to eight prior turns from the same active session as untrusted background; the current message remains the primary request. Jira questions may retrieve an individual issue's details through a project-authorized MCP tool. Report requests above 12,000 characters are refused before evidence retrieval with no batching; if retrieved evidence exceeds the 60,000-character payload cap, the assistant offers session-bound evidence compression or stopping, and only creates a report if compression brings the payload under the cap. Report generation uses authorized RAG/Jira evidence through MCP and the LLM to draft required weekly sections; the chat returns the report link and references. Unsupported system actions are identified clearly. Each user has one active chat session, limited to 100 turns; the UI notifies the user when the limit is reached.

### Resource map
- `data/documents/`: 15 synthetic documents plus manifest (5 requirements, 5 technical, 5 PM)
- `data/jira/issues.json`: 30 sample issue records for Projects ALPHA/BETA/GAMMA
- `data/evaluation/`: 20 labeled issue cases, 20 retrieval queries, 30 RAG cases, 20 agent scenarios, 10 security cases
- `app/mock_jira.py`: working read-only mock Jira API for W5 onward
- `app/mcp/tools/jira_tools.py`: typed, project-authorized read-only Jira tools and local overdue/blocker calculations
- `app/mcp/server.py`: MCP server for authorized W06 evidence capabilities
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
- Legacy search, RAG, and Jira routes still use their training `X-Allowed-Project` control; W06 workflow routes use bearer authentication and server-side project authorization.
- The W5 agent uses synthetic Jira records only, has no write tools, and refuses cross-project requests before tool execution; its local project authorization is a training control, not production authentication.
- Jira-agent API responses include input/output token counts and estimated model price; orchestration and tool handoffs are logged to `logs/agent_log.txt` with the agent name prefix.
- LLM responses are nondeterministic; test using consistent model configuration, recorded prompt versions and human-reviewed evaluations.
- Hidden mentor assessment fixtures must remain **separate from this member-facing kit**.
- The `requirements.txt` pins broad compatible release families; AI Lead should lock tested versions before program rollout.
- No company-specific Git URL, API credentials, staging URLs or mentor contacts are invented. AI Lead must fill those in during kickoff.
