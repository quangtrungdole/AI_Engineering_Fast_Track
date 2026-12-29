# Week 6 — Evidence-grounded report workflow

W06 adds bearer-token authentication, project-scoped report management, user/session-isolated chat, synchronous conversational report generation, revision-bound PM approval, mock-default delivery, audit records, model usage, and a 13-case workflow evaluator. The `Assistant Agent` is implemented by `OpenAIService`, uses at most 20 orchestration turns, and calls project/session-bound MCP tools; Jira questions can retrieve one issue's details as well as project or sprint evidence. Authorized RAG and Jira capabilities are exposed through the MCP stdio server in `app/mcp/server.py`; tool services are under `app/mcp/tools/`. Chat intent is classified by a schema-constrained LLM response using `app/prompts/task_intent.md`; supported intents are allowlisted and classifier failures fail closed. It preserves the existing meeting, search, RAG, and Jira routes.

## Setup

1. Install the project requirements into the existing virtual environment and copy `.env.example` to `.env`.
2. Set `DATABASE_URL` to the local PostgreSQL/pgvector service and set `AUTH_TOKEN_SECRET` to a newly generated random secret (at least 32 random bytes). Never commit `.env` or expose the secret.
3. Set `OPENAI_API_KEY` for normal RAG evidence generation. W06 injected outage cases do not need a model call.
4. Start PostgreSQL, apply the SQL migration, and initialize the RAG index:

    ```bash
    docker compose up -d db
    .venv/bin/python -m app.initializers.setup_rag
    .venv/bin/python -m app.initializers.setup_workflow
    ```

`scripts/run_migrations.py` applies `migrate/001_workflow_schema.sql` once and records the filename in `schema_migrations`; it is safe to rerun. The migration creates workflow tables and the pgvector schema. `app.initializers.setup_rag` applies migrations and ingests/embeds the `data/documents/manifest.json` fixtures. Then `app.initializers.setup_workflow` seeds `ALPHA`, `BETA`, `GAMMA`, and `admin`. Initial password for those four accounts is `123456789x@X`. The three project accounts are PMs for the demo; create ordinary `member` accounts in the admin UI to test PM-only review restrictions. Change demo passwords before any shared/network exposure. See [`docs/database_schema.md`](../../docs/database_schema.md) for tables and relationships.

## Run the app

Start the API; report generation runs synchronously as part of the authenticated chat request, so no worker process is needed for the active chat workflow:

```bash
.venv/bin/uvicorn app.main:app --reload --port 8000
```

The chat asks for missing report details, gathers project-scoped evidence, creates the report in the same request, and returns a report-view link and short references so the full report is reviewed in the Reports popup. User-provided report context over 12,000 characters is refused before RAG/Jira retrieval; it is never batched or continued. If retrieved evidence exceeds the 60,000-character serialized payload cap, the assistant asks to compress evidence or stop. Compression is LLM-based, preserves references and uncertainty, is bound to the same user/project/session for 15 minutes, and creates no report unless the compressed payload fits. Background report-job generation and worker code have been removed. The initial schema migration includes idempotent cleanup of legacy report-job tables/columns for a new database initialization.

## Full browser demo

This walkthrough demonstrates the user-facing flow with the seeded ALPHA project manager. It uses synthetic fixture data and never sends email outside the application.

1. Complete the setup above, start the API, and open `http://127.0.0.1:8000/`.
2. Select **Log in** and sign in as `ALPHA` with the initial password `123456789x@X`. Confirm the header shows the ALPHA project. (Use `admin` only for the cross-project administration demo.)
3. Ask a project evidence question to demonstrate scoped retrieval, for example: `What risks are documented for the ALPHA release? Include the sources.` Review the response and citations. You can also ask `Summarize sprint 12 for ALPHA from Jira.`
4. Ask for a report: `Create a project report for ALPHA sprint 12 covering delivery status, blockers, risks, and next steps. Use the project documents and Jira evidence.` If the agent asks for missing details, answer in chat. Generation is synchronous; wait for the answer containing the report title/content, references, and a **Review and approve this revision** link. Note the report ID shown in the link or in Reports.
5. Follow the approval link (or open **Reports** from the left sidebar). Open the report to inspect its report/project IDs, revision, content, evidence references, conflicts, author/updater, approval state, and `Evidence complete` value. The popup shows completeness for each revision; approval is refused with a clear notification unless the current revision's evidence is complete. As the ALPHA PM, approve the complete current revision and confirm the action.
6. Return to Chat and request `Send report <report-id>`. The agent sends only the current approved revision to `mock://delivery`; it does not send to a real email address. The request is rejected if the revision is incomplete, not approved, or has changed since approval.
7. To demonstrate revision safety, edit the same report in **Reports**, save a change, and observe that a new revision is pending approval. Attempting to send before approving that new revision must be blocked. Approve the new current revision, then send again from chat if desired.
8. Open **Usage** to inspect per-user/model token and estimated-price records. Use the session-reset control in Chat to clear that conversation, or **Log out** from the top-right header when finished.

The seeded ALPHA account is a PM, so it can approve ALPHA reports. A member can view/manage reports allowed by its project role but cannot approve them; a BETA member cannot access ALPHA reports. The three seeded project accounts and `admin` share the documented initial password, so use only in a local demo and change passwords before exposing the app to a network.

## Interfaces and API

- Chat: `http://127.0.0.1:8000/` (or `/view/chat.html`; `/ui/chat.html` is a compatibility alias) — sign in once, see `allowed_project`, and chat about ordinary topics, project documents, and Jira. Ask for a report conversationally; the agent asks for missing details and shows the generated report, references, and approval link in chat. It can send a report only when its current revision is approved, and then only to the mock destination.
- Reports: `http://127.0.0.1:8000/view/reports.html` — list/view revisions and references/conflicts, create/update/delete, approve/reject, and send/resend. Every consequential action asks for confirmation. Delivery is recorded to the mock destination by default (`mock://delivery`); real delivery is not configured and returns an unavailable response rather than sending externally.
- Users: `http://127.0.0.1:8000/view/users.html` — administrator-only user creation/deactivation with project and member/PM role assignment.
- Usage: `http://127.0.0.1:8000/view/usage.html` — per-user model token and estimated-price table; admins may inspect all users.
- Auth: `POST /auth/token` accepts `username` and `password`; use the returned bearer token on protected endpoints. `GET /auth/me` returns the authenticated user's project/role information.
- Workflow API: `/chat/turn`, `/reports`, `/admin/users`, and `/usage`; interactive docs are at `/docs`. The obsolete `/report-jobs` API is no longer available.

Reports retain created/updated timestamps, immutable revision content, references/conflicts, user plus agent authorship where applicable, updater, reviewer, approval timestamp/status, and session attribution. Every update creates a draft revision that can be reviewed directly. The popup shows `Evidence complete` per revision, and approval is blocked unless it is true. Only a complete, current, PM-approved revision can be sent; stale approvals cannot authorize new content. Unknown/unavailable evidence remains explicit and is not described as absent.

## Run and evaluate the 13 scenarios

The exact 10 multi-step workflows and 3 injected failures are documented in [`workflow_scenarios.md`](workflow_scenarios.md). W06-08 verifies oversized user context is refused before evidence retrieval; evidence payload overflow has a separate compress-or-stop choice.

Run these commands from the repository root after completing Setup and starting PostgreSQL. The runner uses the configured database and writes one result per scenario; the evaluator reads that run and checks every recorded validation step:

```bash
.venv/bin/python assignments/w06/run_workflows.py
.venv/bin/python assignments/w06/evaluate_workflows.py
```

The runner initializes the schema and seeded users idempotently, clears demo chat histories and workflow cache for deterministic scenario runs, and exercises the application through its in-process API client. A successful evaluation reports `passed_cases: 13`, `failed_validation_steps: 0`, `unexpected_scenario_ids: []`, and `evaluation_complete: true`. Results are written to `assignments/w06/results/workflow_run.json`, `evaluation_report.json`, and `evaluation_details.csv`; the CSV contains readable outcomes and per-step inputs/outputs, with no elapsed-time column.

**Optional database reset — destructive:** only use this for a disposable local database. It drops every object and all data in the `public` schema of the Compose database `aibootcamp` (PostgreSQL user `training`). Do not run against a database containing data you need. Recreate the schema, then rebuild the RAG index and seed workflow users:

```bash
docker compose up -d db
docker compose exec -T db psql -U training -d aibootcamp -v ON_ERROR_STOP=1 -c 'DROP SCHEMA public CASCADE; CREATE SCHEMA public;'
.venv/bin/python -m app.initializers.setup_rag
.venv/bin/python -m app.initializers.setup_workflow
```

## Safeguards and limitations

- Bearer tokens are signed, expire after one hour, and are never written to audit records. Passwords use PBKDF2-HMAC-SHA256 with per-user random salts.
- Project authorization is enforced in application services and in the Jira tool boundary; session ID is never treated as an authorization credential.
- One active chat session is allowed per user and each session accepts at most 100 turns; session reset clears the active-session binding. Report evidence and successful exact-match read-only RAG/Jira answers are cached for 15 minutes to bound Jira/RAG staleness; the answer cache is user/project-scoped and skips repeat classifier/agent calls. Write/action intents and report drafts are never answer-cached.
- MCP provides a narrow, typed allowlist between model function calls and application capabilities. Trusted code binds the authenticated identity/project/session, while tool schemas and service-side authorization constrain actions; the model cannot access the database directly.
- Log milestones contain step/outcome and user/session identifiers only; credentials, bearer tokens, prompts, evidence bodies, and report contents are excluded.
- User-facing UI failures are generic. Server logs record failure type rather than request content; action audit details exclude passwords, credentials, and bearer tokens.
- The real-email adapter and real send path are intentionally not configured. The mock destination is the only operational delivery target.
- The previous durable-job architecture has been removed; the initial migration includes cleanup of its legacy schema.
- This is a local synthetic-data training implementation, not a production identity, mail, or job-queue deployment.