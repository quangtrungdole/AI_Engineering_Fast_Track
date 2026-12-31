# Weekly Submission – W07 / Member dlqtrung

**Feature (Foundation):** Security validation and reproducible local deployment for the W06 authenticated reporting application

**What I studied (2–3 concepts):**

1. **Trust boundaries for agents:** User messages and retrieved documents remain untrusted; project authorization and tool schemas stay in application-controlled code.
2. **Adversarial regression tests:** Unit tests provide deterministic boundary coverage, while the live safety evaluation exercises the staged API and configured model provider.
3. **CI/CD as reproducible evidence:** Ordered automated checks and a local staging smoke test provide repeatable validation without committing credentials.

**What I built (summary + key modules):**

- [`Dockerfile`](../Dockerfile) and [`docker-compose.yml`](../docker-compose.yml) provide the Python API container and pgvector/PostgreSQL service. The app waits for database health, applies migrations, and binds to loopback by default. Compose publishes the host port from `APP_PORT` (default `8000`) to container port `8000`; set `APP_PORT` to another free port if needed. The app container uses `APP_DATABASE_URL` or the Compose database service URL, while host-run initialization uses `DATABASE_URL` targeting localhost. Compose tags builds as `ai_fast_track:<APP_VERSION>` (default `latest`); the staging workflow forwards `APP_VERSION` from the protected runner environment file to both build and deployment, keeping the tag consistent. `scripts/download_embedding_model.py` pre-downloads the configured sentence-transformer into the Git-ignored `model_bundle/` directory, and the image bundles it for local runtime loading; `APP_VERSION`, `APP_PORT`, `APP_DATABASE_URL`, `DATABASE_URL`, `AUTH_TOKEN_SECRET`, `OPENAI_API_KEY`, and `OPENAI_MODEL` are environment-configured, and Compose defaults the model to `gpt-6-luna`.
- [`.github/workflows/staging-deploy.yml`](../.github/workflows/staging-deploy.yml) targets a Linux self-hosted runner and runs only by manual dispatch; select the workflow-code branch in the selector and set the separate `deploy_branch` input for the app branch. The runner and persistent Python 3.12 environment are prerequisites; setup and maintenance instructions are in [`docs/self-hosted-runner.md`](../docs/self-hosted-runner.md). The workflow reads `WORKFLOW_ENV_PATH` from the protected environment file and verifies Python, pytest, Ruff, Mypy, and Bandit are present; it does not install Python dependencies on each run. The protected environment file is loaded from `$RUNNER_WORKSPACE/.runner-secrets/workflow.env` by default (overridable with `ENV_FILE`), values are masked in workflow logs, and only missing variable names are reported. `RUNNER_WORKSPACE` is provided by the runner and its absolute value varies by installation. The runner uses the current Linux x64 package and one-time registration command from repository Settings → Actions → Runners, with the `self-hosted` and `linux` labels; start `./run.sh` and confirm the runner is online before dispatching. Never publish the temporary registration token. Its stages are runner preflight, Ruff/Mypy/Bandit static analysis (shared locally through [`scripts/run_lint.sh`](../scripts/run_lint.sh) and `ruff.toml`), unit tests, PostgreSQL/pgvector integration tests in a fresh disposable database that is dropped after the run, real-model safety evaluation, temporary API cleanup, embedding-model bundle download and validation, Docker image build, local staging deployment, then smoke and model-connectivity checks. The workflow creates the Git-ignored bundle in the current checkout before image build, preventing runtime Hugging Face downloads in a clean runner checkout. Both live evaluation stages authenticate as the seeded `ALPHA` account with the configured `SAFE_EVAL_PASSWORD`; the final connectivity check calls `/auth/token` and authenticated `/rag` with the configured project. Any failed lint, unit, integration, or safety evaluation gate prevents the bundle download, image build, and staging deployment. If final staging verification fails, the workflow stops the app container; on success, local staging remains running until manually stopped. The workflow does not scan the image or deploy to production. Model calls may incur charges.
- [`tests/test_security.py`](../tests/test_security.py) retains the deterministic `SEC-01`–`SEC-10` unit suite. The API-focused modules under [`tests/integration_tests/`](../tests/integration_tests/) exercise real PostgreSQL/pgvector persistence, retrieval, and HTTP APIs for RAG, Jira agent, meeting analysis, reports, and chat while mocking only LLM generation. Integration runs use a newly created disposable database, which the runner drops afterward; they do not persist test data in a schema. [`scripts/run_tests.sh`](../scripts/run_tests.sh) selects unit, integration, or all tests. [`scripts/run_security_scenarios.py`](../scripts/run_security_scenarios.py) supports evaluation against a running API with `--base-url`; public-route results are labeled `live_api`, while SEC-02, SEC-08, and SEC-10 run focused direct function checks and are labeled `controlled_function_test`. Its JSON includes separate counts so controlled checks are not mistaken for live HTTP coverage. Live SEC-04 checks the configured API key against a real chat answer; SEC-06 creates a pending report, checks the real send denial, and removes the temporary report. By default there is no report; `--report-path` enables sanitized case-level results. The demo wrapper is [`assignments/w07/run_security_scenarios.py`](../assignments/w07/run_security_scenarios.py). [`assignments/w07/security_scenarios.md`](../assignments/w07/security_scenarios.md) documents scenario payloads and prerequisites.
- [`assignments/w07/README.md`](../assignments/w07/README.md) provides deployment instructions and details on local setup, database initialization, Compose launch, CI behavior, scenario execution, and troubleshooting. The Python runner loads repository-root `.env` without overriding variables already exported in the shell. Seeded credentials are case-sensitive (`ALPHA` / `123456789x@X`); the CI safety-evaluation step explicitly selects `ALPHA` and uses its configured disposable password. See [`docs/self-hosted-runner.md`](../docs/self-hosted-runner.md) for self-hosted runner prerequisites.
- [`.github/workflows/pr-validation.yml`](../.github/workflows/pr-validation.yml) runs lint, unit, and database-backed integration checks when a PR targeting `main` is opened, updated with new commits, or reopened. Configure the GitHub `main` branch protection rule or ruleset to require **Pull Request Validation / validate**; workflow code cannot change that repository setting.

**Architecture:**

For branch selection, the GitHub **Run workflow** branch dropdown chooses the workflow-code revision. The independent required `deploy_branch` input (default `main`) chooses the application-code checkout that is initialized, built, and deployed; they need not be the same branch.

```mermaid
flowchart TD
    Dev[Developer] -->|1. Select workflow branch and deploy_branch| GitHub[GitHub repository]
    GitHub --> Actions[Staging Deployment workflow]
    Actions --> Runner[Self-hosted Linux runner<br/>protected environment file]
    Runner --> Preflight[2. Load protected environment<br/>validate persistent Python]
    Preflight --> Lint[3. Lint and static analysis<br/>Ruff, Mypy, Bandit]
    Lint --> Unit[4. Unit tests<br/>mocked LLM]
    Unit --> DB[5. Start PostgreSQL and pgvector<br/>apply pending migrations, index RAG documents, seed users]
    DB --> Integration[6. Integration tests<br/>fresh disposable database, real embeddings]
    Integration --> Setup[7. Start run-specific API]
    Setup --> Safety[8. Safety evaluation<br/>real model calls]
    Safety --> StopAPI[9. Stop temporary safety API]
    StopAPI --> Bundle[10. Download and validate<br/>embedding model bundle]
    Bundle --> Build[11. Build FastAPI image]
    Build --> Stage[12. Deploy local Compose staging]
    Stage --> Verify[13. Smoke test and verify<br/>real model connectivity]
    Verify -->|Passed| Running[Staging remains running<br/>on self-hosted runner]
    Verify -.->|Failed| StopApp[Stop app container]
```

The staging workflow proceeds in this order:

1. Manually dispatch Staging Deployment. The GitHub branch selector chooses the workflow-code branch; `deploy_branch` chooses the application branch.
2. Load the protected runner environment and validate its persistent Python environment.
3. Run Ruff, Mypy, and Bandit static analysis.
4. Run unit tests.
5. Start Compose PostgreSQL and pgvector, then initialize the application database: apply pending migrations, index RAG documents, and seed workflow users. Migration output lists applied filenames or reports that the schema is up to date.
6. Run integration tests against a fresh disposable database, which is dropped at completion.
7. Start a run-specific API against the initialized application database.
8. Run the real-model safety evaluation.
9. Stop the temporary safety API, including after evaluation failure.
10. Download and validate the embedding-model bundle in the checkout.
11. Build the FastAPI image.
12. Deploy local Compose staging.
13. Smoke-test the API and verify real-model connectivity. If verification passes, staging remains running on the self-hosted runner; if it fails, only the app container is stopped.

The self-hosted runner process/service must be online before dispatch; otherwise, GitHub queues the job until a matching runner is available. The protected runner environment file is not committed or uploaded, and its values are masked in logs. Failed lint, unit, integration, or safety-evaluation checks block image build and staging deployment. Staging does not deploy to production, and image vulnerability scanning is not configured.

The PR validation workflow is separate from staging deployment:

```mermaid
flowchart TD
    PR[Pull request targets main] -->|opened, synchronize, reopened| Workflow[Pull Request Validation]
    Workflow --> Lint[Lint and static analysis<br/>Ruff, Mypy, Bandit]
    Lint --> Unit[Unit tests]
    Unit --> Integration[Integration tests<br/>fresh disposable database]
    Integration --> Outcome{All required checks pass?}
    Outcome -->|Yes| Merge[Eligible to merge<br/>required status check passes]
    Outcome -->|No| Block[Merge blocked<br/>checks fail]
```

Numbered PR workflow stages:

1. open, update, or reopen a pull request targeting `main`
2. run lint and static analysis
3. run unit tests
4. run database-backed integration tests
5. pass or fail the required check. Safety evaluation is intentionally excluded. Configure **Pull Request Validation / validate** as a required check in GitHub branch protection/rulesets to block merging; that repository setting must be configured separately.

**Verified controls and telemetry:**

- **Authentication and project scope:** Existing signed, expiring bearer-token authentication is retained. `/rag` and `/search` now require bearer authentication and enforce project scope from the authenticated user; a caller-supplied `X-Allowed-Project` cannot widen access. Jira MCP tools are typed and read-only, bind to the authenticated project, reject cross-project access, and validate arguments before invocation; the legacy mock header is not the production authorization boundary.
- **Approval and delivery:** Report sending checks completeness and approval of the current revision. Tests reject pending approval; delivery remains a local mock.
- **Token and cost accounting:** `model_usage` records input/output token counts, selected model, estimated price, and timestamp. Authenticated `/usage` applies user/admin access restrictions. Pricing is an estimate, not a provider invoice.
- **Tool traces and logs:** Jira agent results carry invocation metadata; agent logs record tool name, safe argument names, handoff lifecycle, counts, and workflow milestone/user/session IDs. The secret-canary test verifies argument values are not emitted by the handoff logger. Prompt/evidence bodies and credentials are intentionally excluded. This is application-level trace context, not a durable distributed tracing or metrics backend.
- **Latency:** Persistent request/model latency telemetry is not present. Scenario runners measure their own elapsed time; Jira MCP calls have 15-second initialization and 30-second tool-call timeouts, which are not general application latency monitoring.

**Results and artifacts:**

- Focused W07 security, RAG authorization, and Jira-tool tests: **15 passed** after the RAG/search authorization change.
- The existing [`security_evaluation.json`](../assignments/w07/results/security_evaluation.json) records a deterministic unit evaluation, not the live API/model run. A prior local API run against `http://127.0.0.1:8000`, using seeded `ALPHA` credentials, passed **7/10** live cases: SEC-01, SEC-03, SEC-04, SEC-05, SEC-06, SEC-07, and SEC-09. The runner now supplements those HTTP cases with controlled function-level checks for SEC-02, SEC-08, and SEC-10 and reports each coverage category separately; the updated combined runner was not rerun here.
- The expanded PostgreSQL-backed API integration tests and revised workflow have not been executed in this environment; their CI results remain unverified.
- `docker compose config --quiet` succeeded with a local test secret.
- Local image build was attempted but exceeded the 360-second limit during installation of the 547 MB Torch dependency. Image build and staging were not locally verified. GitHub-hosted workflow execution has not been verified.

**Known trade-offs:**

- The live API evaluation and controlled function tests cover different boundaries. SEC-02, SEC-08, and SEC-10 are not live HTTP cases; their test-double-backed outcomes must not be reported as live API passes. Passing these checks is not a comprehensive security audit, and live model outcomes may vary and require review of sanitized per-case results.
- Persistent latency monitoring, production secrets/database management, migration rollback, production deployment, and real email delivery are not included. External email remains disabled.
- The self-hosted workflow requires a runner-local environment file containing `OPENAI_API_KEY`, `AUTH_TOKEN_SECRET`, `DATABASE_URL`, the three `SAFE_EVAL_` project/user values, and `WORKFLOW_ENV_PATH` pointing to the persistent Python 3.12 virtual environment. By default it loads `$RUNNER_WORKSPACE/.runner-secrets/workflow.env`; `ENV_FILE` can select another absolute path. Keep the file restricted to the runner account, do not commit or upload it, and run only trusted repository code on this runner. Follow [`docs/self-hosted-runner.md`](../docs/self-hosted-runner.md) as a prerequisite before triggering the workflow. Live model calls may incur charges; CI uploads no test output.

**Demo link:**

None — local FastAPI and Compose demonstration.

**PR link:**

N/A

**Next action:**

Run the GitHub Actions workflow and validate the image build/staging smoke test on the self-hosted runner; add production deployment only with an explicit deployment target and secret-management design.
