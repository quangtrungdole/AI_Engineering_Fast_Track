# W06 Database Schema

The application and pgvector schema are applied from `migrate/001_workflow_schema.sql` using `scripts/run_migrations.py`. The migration runner records applied filenames in `schema_migrations`. The current consolidated migration is intended for fresh database setup; databases that applied earlier migration filenames retain those records, and the migration runner will not replay schema changes already recorded.

## Workflow tables

| Table | Purpose and key relationships |
| --- | --- |
| `app_users` | User identity, full name, password hash, role, allowed project, active state, one `active_chat_session_id`, and its atomically reserved `active_chat_turn_count`. Admin users have no project restriction; other accounts require one project. |
| `reports` | Report identity, project, title, current revision, lifecycle status, soft-delete timestamp, and creation/update timestamps. |
| `report_revisions` | Immutable content and references/conflicts per `(report_id, revision)`, completeness, user/agent authorship, updater, session, and approval state/reviewer/timestamp. Approval belongs to this exact revision. |
| `chat_turns` | User/session-scoped messages, rendered assistant response, intent, model, and timestamp. The service enforces a maximum of 100 turns in the active user session. |
| `action_audit` | User/session/action/project/resource/outcome and non-secret structured metadata for workflow actions. Tokens, passwords, and evidence bodies must not be stored here. |
| `model_usage` | Per-user/session/model token counts, estimated price, and timestamp. |
| `workflow_cache` | JSON evidence and successful read-only chat answer results with request hash and expiry. Report evidence is project-scoped; answer entries include user and project in the cache key. Both expire after 15 minutes. |
| `schema_migrations` | Applied migration filenames used to make migration execution repeatable. |
| `document_chunks` | Project-scoped pgvector evidence store; document/source metadata, chunk positions/content/hash, and 384-dimensional embedding. The migration creates the extension, table, and indexes; `app.initializers.setup_rag` loads and embeds manifest documents. |

## Relationships and authorization

```mermaid
erDiagram
    APP_USERS ||--o{ REPORT_REVISIONS : authors
    APP_USERS ||--o{ REPORT_REVISIONS : updates
    APP_USERS ||--o{ REPORT_REVISIONS : approves
    REPORTS ||--|{ REPORT_REVISIONS : contains
    APP_USERS ||--o{ CHAT_TURNS : owns
    APP_USERS ||--o{ ACTION_AUDIT : performs
    APP_USERS ||--o{ MODEL_USAGE : accrues
```

Application services and MCP tool boundaries enforce project scope; `session_id` is a correlation key and is never an authorization credential. Reports are read/written through authorized services, not directly by agents. A report edit creates a new revision with pending approval, so an approval on an older revision cannot authorize sending the new content.

## Data lifecycle notes

- The cache is an optimization, not a source of truth. Report evidence is project-scoped and successful read-only chat answers are scoped by user and project; both expire after 15 minutes to bound stale Jira/RAG data. Clear `workflow_cache` during a full local reset.
- Exact repeated RAG/Jira questions can reuse a cached final answer, skipping both intent classification and Assistant Agent model calls within the TTL. Write/action intents and report-generation drafts are never cached; report drafting is regenerated from current evidence.
- A database reset is destructive. For a local disposable database only, verify `DATABASE_URL`, drop/recreate the schema, run `app.initializers.setup_rag` to apply migrations and ingest manifest documents, then run `app.initializers.setup_workflow` to seed users, as described in `assignments/w06/README.md`.