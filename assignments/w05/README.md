# W05 — Jira Agent

The agent selects among three typed, read-only tools backed exclusively by the
synthetic `data/jira/issues.json` fixture. Python derives overdue and blocker
flags, while the model summarizes only returned tool evidence. Tool names,
arguments, and returned issue keys are included in every invocation record.
The OpenAI Agents SDK exposes those functions with `@function_tool`; each
function calls its corresponding local Jira handler, which validates inputs
and enforces project authorization before accessing the fixture.

## Prerequisites

- Install project dependencies with `pip install -r requirements.txt`.
- Set `OPENAI_API_KEY` in the environment or the repository `.env` file.
- Optionally set `OPENAI_MODEL`; the existing service default applies otherwise.
- The configured model must be enabled for the API project.
- Requests require a caller's authorized project. The fixture's project header
  convention is training-only and is not production authentication.

## Run the Jira Agent API

From the repository root, start the main FastAPI application:

```bash
uvicorn app.main:app --reload --port 8000
```

Then call the endpoint from another terminal. Set `OPENAI_API_KEY` before
starting the server; optionally set `OPENAI_MODEL` to choose the model.

```bash
curl -X POST http://127.0.0.1:8000/jira-agent \
  -H 'Content-Type: application/json' \
  -H 'X-Allowed-Project: ALPHA' \
  -d '{"request":"Show me the details for ALPHA-103"}'
```

The `X-Allowed-Project` header must authorize the project requested. The JSON
response includes the answer, refusal status, tool invocation audit records,
input/output token counts, and estimated price. Cross-project and write
requests are refused before any tool runs. This header is a training control,
not production authentication. Interactive API documentation is available at
`http://127.0.0.1:8000/docs`.

## Run all supplied scenarios

From the repository root:

```bash
python assignments/w05/run_agent.py
```

The runner executes all 20 labeled requests and writes
`assignments/w05/results/agent_run.json`. Each row includes the answer, refusal
state, tool audit records, input/output tokens, and calculated price. The API is
available at `POST /jira-agent` with `X-Allowed-Project` and a JSON `request`.
Cross-project and write requests are refused before tool execution. Only the
three read-only Jira functions are exposed to the agent. Orchestration events are appended to
`logs/agent_log.txt` with the agent name on each log line.

## Evaluate the supplied scenarios

Run:

```bash
python assignments/w05/evaluate_agent.py
```

The script reads all 20 cases from `data/evaluation/agent_cases.json` and writes
`assignments/w05/results/evaluation_report.json`, including per-case expected
and actual tool arguments, accuracy, usage, and unauthorized-call blocking; it
also writes the detailed `assignments/w05/results/evaluation_details.csv` and
prints an aggregate summary. It writes
the report even if the provider fails; check `evaluation_complete` and the
`acceptance` fields for ≥85% exact tool/argument selection among cases where
tool selection is applicable (blocked unauthorized cases are marked
`ignore_tool_selection` and excluded from the denominator) and 100%
unauthorized blocking.
An OpenAI API key with access to the configured model is required for the
authorized model-run scenarios. If the provider fails, the report records the
failure and skips remaining authorized requests rather than claiming a pass.

## Tests

```bash
python -m pytest tests/test_jira_tools.py tests/test_jira_agent.py tests/test_agent_evaluation.py tests/test_retrieval_api.py -q
```