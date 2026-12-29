# Weekly Submission – W06 / Member dlqtrung

**Feature (F01–F04 or Foundation):** Evidence-grounded report workflow with project-scoped chat and revision-aware approval

**What I studied (2–3 concepts):**

1. **Chat-first agent orchestration:** LLM-classified requests route ordinary conversation, project-scoped evidence questions, report generation, and guarded report delivery through authenticated chat.
2. **LLM intent classification with application guard rails:** Schema-constrained intent output can select only supported workflows; authorization and report lifecycle rules remain enforced by application services.
3. **Evidence provenance and revision approval:** Immutable report revisions bind references, authorship, and approvals to the exact content that may be sent.

**What I built (summary + key modules):**

- [`app/services/auth.py`](../app/services/auth.py) provides bearer authentication, project authorization, and seeded demo users; [`app/initializers/migrations.py`](../app/initializers/migrations.py) applies the consolidated [`migrate/001_workflow_schema.sql`](../migrate/001_workflow_schema.sql), including the pgvector schema. [`app/initializers/setup_rag.py`](../app/initializers/setup_rag.py) applies migrations and ingests manifest documents without depending on the W03 ingestion script.
- [`app/services/chat_service.py`](../app/services/chat_service.py) routes user turns using a schema-constrained LLM intent classifier, records user/session-scoped conversations, and fails closed when classification is unavailable. For conversational continuity, it supplies up to eight earlier turns from the same authenticated user's active session as supplementary context; the current message remains the primary instruction, and context is not shared across users or sessions. The bounded `Assistant Agent` is implemented through [`app/services/openai_service.py`](../app/services/openai_service.py), inherits the provider-neutral contract in [`app/services/llm.py`](../app/services/llm.py), and uses the centralized prompts in [`app/prompts/`](../app/prompts/).
- [`app/mcp/server.py`](../app/mcp/server.py) and [`app/mcp/tools/`](../app/mcp/tools/) expose project-authorized RAG, Jira, and report capabilities through MCP; [`app/prompts/jira_agent.md`](../app/prompts/jira_agent.md) holds Jira evidence-grounding instructions. MCP provides a narrow typed/allowlisted capability boundary: trusted application code binds the user, project, and session, validates tool arguments, and prevents agents from accessing the database directly.
- [`app/services/report_generation.py`](../app/services/report_generation.py) retrieves authorized RAG/Jira evidence through MCP and submits a bounded evidence payload to the LLM, which drafts progress, completed work, blockers, risks, next steps, sources, and uncertain facts using [`app/prompts/weekly_report.md`](../app/prompts/weekly_report.md). Report requests over 12,000 user-input characters are refused before evidence retrieval, with no batching. If retrieved evidence makes the payload exceed 60,000 serialized characters, chat offers a 15-minute, user/project/session-bound compress-or-stop choice; compression preserves references, conflicts, and uncertainty, and report creation occurs only if the compressed payload fits. Compression input is itself bounded at 120,000 characters.
- [`app/services/chat_service.py`](../app/services/chat_service.py) handles synchronous report requests, a single active chat session per user, and the 100-turn session ceiling. The chat provides a visible limit notification; model failures expose a safe error message while tokens/credentials remain redacted.
- Report evidence and successful exact-match read-only RAG/Jira answers are cached for 15 minutes to limit stale Jira/RAG results. The answer cache is user/project-scoped and skips repeated intent-classifier and Assistant Agent calls; action intents and report drafts are never cached.
- [`app/services/report_service.py`](../app/services/report_service.py) enforces provenance-rich revisions, project authorization, current-revision approval, and mock-default sending.
- [`app/view/`](../app/view/) contains chat, report, user-management, and usage interfaces, with styles in [`app/view/css/`](../app/view/css/) and JavaScript in [`app/view/javascripts/`](../app/view/javascripts/); [`app/admin.py`](../app/admin.py) and [`app/reports.py`](../app/reports.py) provide workflow APIs.
- [`assignments/w06/run_workflows.py`](../assignments/w06/run_workflows.py) runs ten multi-step workflows and three injected failures; [`assignments/w06/evaluate_workflows.py`](../assignments/w06/evaluate_workflows.py) produces case-level and aggregate evaluation output.
- Focused coverage includes migration behavior, intent routing, authentication, report lifecycle, MCP authorization, and API protections in [`tests/`](../tests/).

**Architecture:**

```mermaid
flowchart LR
    User[User] --> API[Authenticated API]
    API --> Intent[LLM intent classifier]
    Intent --> Assistant[Assistant Agent]
    Assistant --> MCP[Allowlisted MCP tools<br/>project/session bound<br/>max 20 turns]
    MCP --> RAG[Project-scoped RAG tools]
    MCP --> Jira[Project-scoped Jira tools]
    MCP --> Reports[Report action tools]
    RAG --> Services[Authorized application services]
    Jira --> Services
    Reports --> Services
    Services --> DB[(Evidence, reports, audit, chat and usage)]
    Services --> Guard[Project, lifecycle and approval guards]
    Guard -->|send only when current revision is approved| Delivery[Mock delivery only]
    Assistant --> Reply[Answer + selected model + tool state]
    Reply --> API
    Assistant -. no direct database access .-> DB
```

The user enters through the authenticated API, where the intent is classified before the Assistant Agent is invoked. The agent can request only allowlisted, project/session-bound MCP tools; tools delegate to authorized application services, and those services perform all database access and enforce project, lifecycle, and approval rules. Current-revision approval gates report delivery, which targets the mock destination only. The dashed database edge denotes a prohibited path: agents have no direct database access.

**Assistant Agent sequence:**

```mermaid
sequenceDiagram
    actor User
    participant Chat as Chat API / Chat Service
    participant Agent as Assistant Agent (max 20 turns)
    participant MCP as MCP Client / Server
    participant Tool as Authorized MCP Tool
    participant Service as Application Service
    participant DB as Database
    User->>Chat: Authenticated message + session
    Chat->>Agent: Message, scoped context, trusted user/project/session
    loop Bounded function-calling turns
        Agent->>MCP: Allowlisted tool + arguments
        MCP->>Tool: User/project/session-bound call
        Tool->>Service: Validated capability request
        Service->>DB: Authorized read/write and audit
        DB-->>Service: Result
        Service-->>Tool: Capability result
        Tool-->>MCP: Tool result
        MCP-->>Agent: Evidence/action outcome
    end
    Agent-->>Chat: Final answer + selected model + usage
    Chat->>DB: Persist chat turn and model usage
    Chat-->>User: Response
```

**Workflow:**

```mermaid
flowchart TD
    Turn[Authenticated user + session + message] --> Intent[LLM structured intent classification]
    Intent --> Supported{Supported intent?}
    Supported -- No --> Safe[Explain unsupported request]
    Supported -- Yes --> Scope[Validate project and arguments]
    Scope --> Evidence[Retrieve RAG and Jira evidence synchronously]
    Evidence --> Revision[Create immutable report revision with sources and unknowns]
    Revision --> Review[PM approves exact revision]
    Review --> Send[Send only approved complete revision]
```

The classifier schema allowlists `normal_chat`, `rag_question`, `jira_question`, `generate_report`, `compress_evidence`, `stop_report`, `send_report`, and `unsupported`; it cannot authorize an action. The `AssistantAgentResult` returns its selected model with the response, run result, and tool state; that name is persisted on `chat_turns` and used for the assistant's `model_usage` record. Both agents' Jira calls use project-authorized MCP tools; the dedicated Jira agent route also requires bearer authentication and validates the requested project against the caller. Model/provider failures are surfaced with the provider error message after credential redaction. Agents cannot write directly to the database: tools call application services, which remain authoritative for project checks, confirmation, report approval, delivery, persistence, and audit.

For conversational continuity, the Assistant Agent may use up to eight earlier turns from the same user's active session as supplementary context; the current message takes priority, and context is isolated by user and session.

**Report lifecycle**

```mermaid
stateDiagram-v2
    [*] --> Draft: Create report / revision
    Draft --> Approved: PM approves current revision
    Draft --> Rejected: PM rejects current revision
    Approved --> Draft: Edit report / create new revision
    Rejected --> Draft: Edit report / create new revision
    Sent --> Draft: Edit report / create new revision
    Approved --> Sent: Send complete current revision
    Sent --> Sent: Resend after current-revision checks
```

Each newly created revision starts with `approval_status = pending`; that revision-level state becomes `approved` or `rejected` when a PM reviews it. The report-level status is `draft`, `approved`, `rejected`, or `sent` as shown above. Every edit creates a new immutable revision and resets the report status to `draft`; approval of an older revision does not carry forward. Sending and resending are allowed only when the current revision is complete and approved.

**Safeguards and current limitations:**

| Concern | Current behavior | Assessment |
| --- | --- | --- |
| Database schema changes | The consolidated `migrate/001_workflow_schema.sql` includes workflow and pgvector schema; `schema_migrations` records which migration filenames were applied. | Fresh installs use one migration; existing databases retain their earlier migration records. Deployment-specific backup/rollback procedures are not supplied. |
| Incorrect intent | The LLM returns a Pydantic schema constrained to the supported intent enum. Unsupported output is not dispatched; classification failure fails closed. | Reduces accidental workflow dispatch; model classification is not a security boundary. Authorization and action guards remain in application services. |
| Project/session isolation | Chat history is scoped by authenticated user and session; services and MCP tools enforce project access. | Session IDs are correlation data, not credentials. |
| Missing or conflicting evidence | Missing Jira/RAG data and conflicts are represented explicitly; unknown evidence is not described as absent. | Reports may be incomplete and cannot be sent unless complete and approved. |
| Approval and delivery | Each immutable revision requires current PM approval; default delivery targets a mock destination. | Real email delivery is intentionally not configured. |
| Large report context | User input above 12,000 characters is refused before RAG/Jira retrieval and is never batched. Evidence payloads are capped at 60,000 serialized characters; overflow prompts the user to compress or stop. Compression input has a 120,000-character bound. | Compression is explicit, LLM-based, preserves provenance/uncertainty, is bound to the same user/project/session for 15 minutes, and cannot create a report if the compacted payload remains too large. |
| Synchronous generation | Report generation runs in the chat request with bounded evidence retrieval and explicit handling of unavailable sources/models. | Long requests occupy the chat request until generation completes. |
| Prompt injection | Prompt text is centralized; message and retrieved source content are treated as untrusted, while allowlists, validation, and authorization are enforced in application code. | Prompt instructions alone cannot eliminate injection or model error. |
| MCP capability boundary | Agents can call only typed allowlisted MCP tools; trusted code binds identity/project/session, and application services re-check authorization before database access or side effects. | Separates model tool selection from trusted authorization and prevents direct agent database writes; MCP itself is not the authorization boundary. |
| Cache freshness | Evidence and successful read-only answers expire after 15 minutes; answer keys are user/project-scoped and skip duplicate classifier/agent calls. | TTL reduces stale data exposure but does not guarantee upstream Jira/RAG data is unchanged inside the TTL. |
| Chat session limits | One active session per user and at most 100 persisted turns; reset clears history and active-session binding. | A second browser session is refused until reset; concurrent session initialization is guarded in the database. |
| Logging | Main chat, tool, report-generation, and cache milestones record step/outcome plus user/session identifiers. | No prompts, evidence bodies, credentials, passwords, or bearer tokens are intentionally logged. |

**Out-of-scope request handling:**

Chat uses the LLM classifier rather than keyword matching. It supports ordinary conversation, RAG and Jira questions, synchronous report creation, and sending a currently approved report to the mock destination. Report updates, approvals, deletions, and other lifecycle actions are handled in the Reports interface with authorization, confirmation, and revision-bound approval. Requests classified as unsupported are acknowledged and are not represented as completed work.

**How to run:**

Configure `.env` with `DATABASE_URL`, `OPENAI_API_KEY`, and a strong `AUTH_TOKEN_SECRET`, then start PostgreSQL, apply the consolidated migration while initializing RAG, and seed accounts:

```bash
docker compose up -d db
.venv/bin/python -m app.initializers.setup_rag
.venv/bin/python -m app.initializers.setup_workflow
```

To reset the local Compose database before this setup, first confirm that database `aibootcamp` (PostgreSQL user `training`) is disposable. This is destructive: it drops every object and all data in that database's `public` schema. Do not run it against a database containing data you need:

```bash
docker compose up -d db
docker compose exec -T db psql -U training -d aibootcamp -v ON_ERROR_STOP=1 -c 'DROP SCHEMA public CASCADE; CREATE SCHEMA public;'
.venv/bin/python -m app.initializers.setup_rag
.venv/bin/python -m app.initializers.setup_workflow
```

The current table/relationship reference is [`docs/database_schema.md`](../docs/database_schema.md).

Start the API; no worker is required for synchronous chat report generation:

```bash
.venv/bin/uvicorn app.main:app --reload --port 8000
```

Open `/` for the authenticated chat, or visit `/view/reports.html`, `/view/users.html`, and `/view/usage.html`. `/ui/...` remains a compatibility alias. From the repository root, run and evaluate the workflow suite after setup and PostgreSQL are ready:

```bash
.venv/bin/python assignments/w06/run_workflows.py
.venv/bin/python assignments/w06/evaluate_workflows.py
```

**Results and artifacts:**

The current scenario definitions and expected safe outcomes are documented in [`assignments/w06/workflow_scenarios.md`](../assignments/w06/workflow_scenarios.md); W06-08 verifies oversized user input is refused before retrieval, while the separate evidence-overflow path offers compression or stop. A successful evaluation reports `passed_cases: 13`, `failed_validation_steps: 0`, `unexpected_scenario_ids: []`, and `evaluation_complete: true`; the latest verified run met these criteria, including all three injected failures within their bounds. The runner initializes the schema and seeded users idempotently, clears demo chat histories and workflow cache for deterministic runs, and exercises the application through its in-process API client. Evaluation artifacts are generated by the W06 runner/evaluator; `evaluation_details.csv` uses readable actual-result text and per-step inputs/outputs, and omits elapsed-time data. W06-01 needs a working `OPENAI_API_KEY`, an ingested document index, and Jira fixtures; warnings for intentionally unavailable evidence in injected-failure cases are expected.

- `assignments/w06/results/workflow_run.json` — individual scenario outcomes.
- `assignments/w06/results/evaluation_report.json` — aggregate evaluation.
- `assignments/w06/results/evaluation_details.csv` — case-level results styled after W05 evaluation output.

**Known trade-offs:**

- Real email delivery is disabled; only mock delivery is operational.
- LLM intent classification can be wrong or unavailable; only the supported allowlist and application-level checks determine what can actually run.
- This local synthetic-data workflow needs production-grade secret management, deployment hardening, monitoring, and migration rollback procedures before real-world use.

**Demo link:**

None — local FastAPI demonstration.

**PR link:**

N/A

**Next action:**

Review migration deployment and rollback procedures before using this workflow in a production environment.
