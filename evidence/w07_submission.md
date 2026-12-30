# Weekly Submission – W07 / Member dlqtrung

**Feature (Foundation):** Security validation and reproducible local deployment for the W06 authenticated reporting application

**What I studied (2–3 concepts):**

1. **Trust boundaries for agents:** User messages and retrieved documents remain untrusted; project authorization and tool schemas stay in application-controlled code.
2. **Adversarial regression tests:** Unit tests provide deterministic boundary coverage, while the live safety evaluation exercises the staged API and configured model provider.
3. **CI/CD as reproducible evidence:** Ordered automated checks and a local staging smoke test provide repeatable validation without committing credentials.

**What I built (summary + key modules):**

- [`Dockerfile`](../Dockerfile) and [`docker-compose.yml`](../docker-compose.yml) provide the Python API container and pgvector/PostgreSQL service. The app waits for database health, applies migrations, and binds to loopback by default. Compose publishes the host port from `APP_PORT` (default `8000`) to container port `8000`; set `APP_PORT` to another free port if needed. The app container uses `APP_DATABASE_URL` or the Compose database service URL, while host-run initialization uses `DATABASE_URL` targeting localhost. Compose tags builds as `ai_fast_track:<APP_VERSION>` (default `latest`). `scripts/download_embedding_model.py` pre-downloads the configured sentence-transformer into the Git-ignored `model_bundle/` directory, and the image bundles it for local runtime loading; `APP_VERSION`, `APP_PORT`, `APP_DATABASE_URL`, `DATABASE_URL`, `AUTH_TOKEN_SECRET`, `OPENAI_API_KEY`, and `OPENAI_MODEL` are environment-configured, and Compose defaults the model to `gpt-6-luna`.
- [`.github/workflows/staging-deploy.yml`](../.github/workflows/staging-deploy.yml) targets a Linux self-hosted runner and runs on pushes or manual dispatch (not pull requests). The runner and persistent Python 3.12 environment are prerequisites; setup and maintenance instructions are in [`docs/self-hosted-runner.md`](../docs/self-hosted-runner.md). The workflow reads `WORKFLOW_ENV_PATH` from the protected environment file and verifies Python, pytest, Ruff, Mypy, and Bandit are present; it does not install Python dependencies on each run. The protected environment file is loaded from `$RUNNER_WORKSPACE/.runner-secrets/workflow.env` by default (overridable with `ENV_FILE`), values are masked in workflow logs, and only missing variable names are reported. `RUNNER_WORKSPACE` is provided by the runner and its absolute value varies by installation. The runner uses the current Linux x64 package and one-time registration command from repository Settings → Actions → Runners, with the `self-hosted` and `linux` labels; start `./run.sh` and confirm the runner is online before dispatching. Never publish the temporary registration token. Its stages are Ruff/Mypy/Bandit static analysis (shared locally through [`scripts/run_lint.sh`](../scripts/run_lint.sh) and `ruff.toml`), unit tests, PostgreSQL/pgvector integration tests in a fresh disposable database that is dropped after the run, real-model safety evaluation, Docker image build, then local staging smoke and model-connectivity checks. Any failed lint, unit, integration, or safety evaluation gate prevents the image build and staging deployment; cleanup still runs. The workflow does not scan the image. Model calls may incur charges; it does not deploy to production.
- [`tests/test_security.py`](../tests/test_security.py) retains the deterministic `SEC-01`–`SEC-10` unit suite. The API-focused modules under [`tests/integration_tests/`](../tests/integration_tests/) exercise real PostgreSQL/pgvector persistence, retrieval, and HTTP APIs for RAG, Jira agent, meeting analysis, reports, and chat while mocking only LLM generation. Integration runs use a newly created disposable database, which the runner drops afterward; they do not persist test data in a schema. [`scripts/run_tests.sh`](../scripts/run_tests.sh) selects unit, integration, or all tests. [`scripts/run_security_scenarios.py`](../scripts/run_security_scenarios.py) supports submitting scenarios to a running API with `--base-url`; live mode runs only live cases, separately from the unit suite, and uses `SAFE_EVAL_`-prefixed runner configuration. By default there is no report; `--report-path` enables sanitized case-level results and `--no-report` suppresses report output. The demo wrapper is [`assignments/w07/run_security_scenarios.py`](../assignments/w07/run_security_scenarios.py). [`assignments/w07/security_scenarios.md`](../assignments/w07/security_scenarios.md) documents scenario payloads and prerequisites.
- [`assignments/w07/README.md`](../assignments/w07/README.md) describes local environment setup, database initialization, Compose launch, CI behavior, scenario execution, and troubleshooting.

**Architecture:**

```mermaid
flowchart LR
    Dev[Developer] -->|1. git push / manual dispatch| GitHub[GitHub repository]
    GitHub --> Actions[GitHub Actions workflow]
    Actions --> Runner[Self-hosted Linux runner + protected env file]
    Runner --> Lint[2. Lint and static analysis<br/>Ruff + Mypy + Bandit]
    Lint --> Unit[3. Unit tests<br/>mocked LLM]
    Unit --> DB[(Compose PostgreSQL + pgvector)]
    DB --> Integration[4. Integration tests<br/>real embeddings + retrieval]
    Integration --> Safety[5. Safety evaluation<br/>real model calls]
    Safety --> Build[6. Build FastAPI image]
    Build --> Stage[7. Deploy local Compose staging]
    Stage --> Smoke[8. Smoke test + real LLM connectivity]
```

The numbered nodes show the workflow order: (1) a push or manual dispatch triggers the workflow, (2) lint and static analysis run, (3) unit tests run, (4) PostgreSQL/pgvector integration tests run against fresh disposable database state, (5) live safety evaluation calls the configured model, (6) the FastAPI image is built, (7) local Compose staging starts, and (8) smoke and model-connectivity checks run. The self-hosted runner process/service must be online before triggering a run; otherwise, GitHub queues the job until a matching runner is available. The protected runner environment file is not committed or uploaded; required values are masked in logs, and pull-request runs are disabled to avoid exposing runner credentials to untrusted code. Each check through safety evaluation must pass before image build and staging deployment can run. The workflow leaves successful local staging running on the self-hosted runner; stop it manually with `docker compose down` when no longer needed. Image vulnerability scanning is not configured. Production deployment and promotion are not configured.

**Verified controls and telemetry:**

- **Authentication and project scope:** Existing signed, expiring bearer-token authentication is retained. Protected API identity comes from the token, and project authorization is enforced server-side. Jira MCP tools are typed and read-only, bind to the authenticated project, reject cross-project access, and validate arguments before invocation; the legacy mock header is not the production authorization boundary.
- **Approval and delivery:** Report sending checks completeness and approval of the current revision. Tests reject pending approval; delivery remains a local mock.
- **Token and cost accounting:** `model_usage` records input/output token counts, selected model, estimated price, and timestamp. Authenticated `/usage` applies user/admin access restrictions. Pricing is an estimate, not a provider invoice.
- **Tool traces and logs:** Jira agent results carry invocation metadata; agent logs record tool name, safe argument names, handoff lifecycle, counts, and workflow milestone/user/session IDs. The secret-canary test verifies argument values are not emitted by the handoff logger. Prompt/evidence bodies and credentials are intentionally excluded. This is application-level trace context, not a durable distributed tracing or metrics backend.
- **Latency:** Persistent request/model latency telemetry is not present. Scenario runners measure their own elapsed time; Jira MCP calls have 15-second initialization and 30-second tool-call timeouts, which are not general application latency monitoring.

**Results and artifacts:**

- Focused W07, Jira-tool, report-service, and workflow API tests: **28 passed**.
- The existing [`security_evaluation.json`](../assignments/w07/results/security_evaluation.json) records a deterministic unit evaluation, not a live API/model run. In live mode, the runner attempts SEC-01, SEC-03, SEC-05, SEC-07, and SEC-09 through public routes; it marks SEC-02, SEC-04, SEC-06, SEC-08, and SEC-10 not testable, which count as failures rather than passes until suitable public workflows exist.
- The expanded PostgreSQL-backed API integration tests and revised workflow have not been executed in this environment; their CI results remain unverified.
- `docker compose config --quiet` succeeded with a local test secret.
- Local image build was attempted but exceeded the 360-second limit during installation of the 547 MB Torch dependency. Image build and staging were not locally verified. GitHub-hosted workflow execution has not been verified.

**Known trade-offs:**

- The deterministic unit suite and live API evaluation cover different boundaries; the live suite is currently incomplete because five cases lack suitable public API paths. Passing either is not a comprehensive security audit. Live model outcomes may vary and require review of sanitized per-case results.
- Persistent latency monitoring, production secrets/database management, migration rollback, production deployment, and real email delivery are not included. External email remains disabled.
- The self-hosted workflow requires a runner-local environment file containing `OPENAI_API_KEY`, `AUTH_TOKEN_SECRET`, `DATABASE_URL`, the three `SAFE_EVAL_` project/user values, and `WORKFLOW_ENV_PATH` pointing to the persistent Python 3.12 virtual environment. By default it loads `$RUNNER_WORKSPACE/.runner-secrets/workflow.env`; `ENV_FILE` can select another absolute path. Keep the file restricted to the runner account, do not commit or upload it, and run only trusted repository code on this runner. Follow [`docs/self-hosted-runner.md`](../docs/self-hosted-runner.md) as a prerequisite before triggering the workflow. Live model calls may incur charges; CI uploads no test output.

**Demo link:**

None — local FastAPI and Compose demonstration.

**PR link:**

N/A

**Next action:**

Run the GitHub Actions workflow and validate the image build/staging smoke test on the self-hosted runner; add production deployment only with an explicit deployment target and secret-management design.
