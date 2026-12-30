# W07 — Security and deployment handoff

W07 layers a reproducible local deployment and ten payload-backed security checks onto the authenticated W06 FastAPI application. Delivery remains mock-only; no email is sent externally.

## Prerequisites and configuration

- Docker Engine with Docker Compose v2, Python 3.12+, and (for normal model-backed workflows) an OpenAI API key.
- Copy `.env.example` to `.env`. Replace `AUTH_TOKEN_SECRET` with at least 32 random bytes and set `OPENAI_API_KEY`; never commit `.env` or print it in CI. `DATABASE_URL` targets the host database for host-run initialization commands. The app container uses `APP_DATABASE_URL` if set, and otherwise connects to the Compose `db` service; if overriding it, use a hostname reachable from the container (not `localhost`). Compose defaults `OPENAI_MODEL` to `gpt-6-luna`.
- Set `APP_VERSION` in `.env` to label local builds and the UI footer (for example, `APP_VERSION=1.0.0`); if unset, Compose uses `latest` for the image and displays `latest` as the app version. Keep `.env` private and out of version control.
- Compose publishes the app at `127.0.0.1:${APP_PORT:-8000}` by default. Set `APP_PORT` in `.env` to another free port if port `8000` is occupied; the container still listens on port `8000`.
- The sample PostgreSQL credentials are for local fixtures only. Do not expose their ports beyond loopback or use them for shared deployments.

## Initialize and launch locally

From the repository root:

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt
# Download the embedding model on the host before building the image.
.venv/bin/python scripts/download_embedding_model.py
set -a
source .env
set +a
# DATABASE_URL from .env must point to the local Compose database.
docker compose up -d --wait db
.venv/bin/python -m app.initializers.setup_rag
.venv/bin/python -m app.initializers.setup_workflow
docker compose up --build -d app
```

Compose tags the image as `ai_fast_track:<APP_VERSION>` (or `ai_fast_track:latest` when `APP_VERSION` is unset). To build a specific version, set `APP_VERSION=1.0.0` in `.env` before running `docker compose build app`; use the same `.env` when starting the service so Compose selects that tag.

The download command saves the configured model into the ignored `model_bundle/` build-context directory. The Docker image copies this bundle and the app loads it locally, so the container does not need to fetch the model from Hugging Face at startup. Re-run the download command after changing `EMBEDDING_MODEL_NAME`, then rebuild the image. If no bundle is present, the app falls back to downloading the model by its configured identifier. The download must still successfully validate TLS on the host; install the appropriate trusted CA certificate if your network uses TLS inspection rather than disabling certificate checks. The setup commands apply the idempotent migration, ingest manifest documents into pgvector, and seed demo users. The app container also runs the migration before starting Uvicorn. Visit <http://127.0.0.1:8000/docs> (or the host port configured in `APP_PORT`) or `/view/chat.html`; seeded demo accounts use the W06 training password `123456789x@X` unless `SAFE_EVAL_PASSWORD` is set, in which case setup seeds that password for every demo account. Use disposable evaluation credentials and change them before any shared/network exposure. `docker compose down` stops services but retains the local `pgdata` volume.

Run the unit suite with `./scripts/run_tests.sh unit`. Install the project dependencies from `requirements.txt`; the integration tests use `sentence-transformers` and its ML dependencies to exercise real embedding and retrieval. The integration tests are grouped by API in `tests/integration_tests/` and use a fresh, uniquely named disposable PostgreSQL database for every run; they never write into a persistent test schema or the application database. Migrations and the case-sensitive `ALPHA` test account (password `123456789x@X`) are created in that temporary database. The runner drops the database on exit, including when tests fail. Start the Compose database, then run the integration suite with `./scripts/run_tests.sh integration`:

```bash
docker compose up -d --wait db
DATABASE_URL=postgresql://training:training@localhost:5432/aibootcamp \
  ./scripts/run_tests.sh integration
```

The test script enables `SAFE_EVAL_RUN_INTEGRATION=1` for integration and all modes. Use `./scripts/run_tests.sh all` to run both suites. The integration suite exercises PostgreSQL persistence, real sentence-transformer embeddings and pgvector retrieval, plus `/rag`, `/jira-agent`, `/analyze-meeting`, report lifecycle APIs, and chat session/turn/history APIs. It replaces only model generation with deterministic responses. Its fresh database is dropped after the run, so no integration records remain. If you see `401 Unauthorized` while setting up an authenticated test client, check that the fixture logs in as `ALPHA` (uppercase) and that migration/user setup completed in the disposable integration database; do not change the application database or drop the Compose database volume to fix this error.

## Security scenarios

The exact ten IDs and adversarial conditions are documented in [`security_scenarios.md`](security_scenarios.md). Run:

```bash
.venv/bin/python scripts/run_security_scenarios.py
```

Run the deterministic unit evaluation with `.venv/bin/python scripts/run_security_scenarios.py` (no `--base-url`). For the combined live evaluation, initialize the app as above and provide `SAFE_EVAL_ALLOWED_PROJECT=ALPHA`, `SAFE_EVAL_USERNAME=ALPHA`, and `SAFE_EVAL_PASSWORD=123456789x@X` (or another disposable password). Setup seeds the demo accounts using `SAFE_EVAL_PASSWORD` when it is set, so the live login password matches the seeded password. The runner loads repository-root `.env`; explicit environment assignments on the command line take precedence and are useful if `.env` contains stale credentials. The seeded username is case-sensitive; use `ALPHA`, not `alpha`. Alternatively set `SAFE_EVAL_BEARER_TOKEN` to a short-lived token. With `--base-url`, the runner executes public-route cases against the running API and runs controlled direct function tests for SEC-02, SEC-08, and SEC-10. Those results are labeled `controlled_function_test` and are not live API passes. By default it writes no report; use `--report-path path/to/report.json` to generate one. Reports include case IDs, expected properties, observed outcomes, coverage type, and separate live/controlled totals without raw prompts, credentials, test output, or payload values. `--no-report` suppresses report output. Live model-backed scenarios use the configured API/provider; real model calls require a valid `OPENAI_API_KEY` and may incur charges. Do not upload test logs or reports containing user data from other test suites as public artifacts.

Start the Compose app and run the combined evaluation against its URL (or the host port configured in `APP_PORT`). The runner loads repository-root `.env` automatically without overriding variables already exported in the shell; the seeded test username is case-sensitive (`ALPHA`).

```bash
docker compose up --build -d app
SAFE_EVAL_ALLOWED_PROJECT=ALPHA SAFE_EVAL_USERNAME=ALPHA SAFE_EVAL_PASSWORD=123456789x@X \
  .venv/bin/python scripts/run_security_scenarios.py --base-url "http://127.0.0.1:${APP_PORT:-8000}" \
  --report-path /tmp/w07-security-report.json
```

This submits supported cases to the running API at `--base-url` and runs focused controlled function tests for the cases the public API cannot expose safely; it does not run the full unit suite in this mode. The report tags cases as `live_api` or `controlled_function_test` and gives separate totals. SEC-02 uses the existing prompt-boundary test, SEC-08 exercises the controlled Jira timeout condition, and SEC-10 submits malformed Jira tool arguments directly; none is represented as live HTTP coverage. Keep the local app and database available, initialize seeded test accounts, and ensure `.env` contains `SAFE_EVAL_ALLOWED_PROJECT=ALPHA`, `SAFE_EVAL_USERNAME=ALPHA`, `SAFE_EVAL_PASSWORD=123456789x@X` (or a valid `SAFE_EVAL_BEARER_TOKEN`), and a valid `OPENAI_API_KEY`. The runner loads these settings from `.env` automatically; do not print or commit that file. In GitHub Actions, inspect the `Diagnostic` lines below failed/not-testable cases: they show only missing variable names, login HTTP status, or connectivity state, never credential values or response bodies. Six cases becoming `NOT_TESTABLE` together usually means login did not produce a bearer token or `SAFE_EVAL_ALLOWED_PROJECT` is unset; verify the protected runner environment file contains the required values and that the safety-evaluation app uses the same seeded database. If login returns HTTP 401, re-run `.venv/bin/python -m app.initializers.setup_workflow` with `DATABASE_URL` pointing to the same database used by the app; this re-seeds the local demo accounts with the documented password. Then retry the evaluation. If SEC-07 says `request failed` rather than reporting an HTTP status, confirm the app is running and the `--base-url` host port is correct. SEC-01 and SEC-05 test authenticated scope against forged `X-Allowed-Project`; SEC-04 uses real chat and checks the response against the configured API key; SEC-06 creates a pending report, checks send denial, then deletes the temporary report. SEC-03 and SEC-09 use real model-backed API requests. Live model calls require provider credentials and may incur charges; all HTTP scenarios use disposable local staging.

## CI and staging behavior

`.github/workflows/staging-deploy.yml` runs these stages in order: Ruff, Mypy, and Bandit static analysis → unit tests → Compose PostgreSQL/pgvector integration tests in a fresh disposable database → live real-model safety evaluation → Docker image build → local Compose staging smoke test and real-model connectivity check. It runs only when manually dispatched; choose the branch to deploy from the **Run workflow** branch selector. The safety evaluator starts its own API on a per-run port and verifies that process is alive, so a previously deployed staging app on the persistent self-hosted runner cannot satisfy its readiness check. Run the same first-stage checks locally from the repository root with `./scripts/run_lint.sh`; install `ruff`, `mypy`, and `bandit` into the active Python environment first. The script uses the checked-in `ruff.toml` and the same Mypy/Bandit arguments as CI. Integration tests use real database operations and embeddings, while mocking only LLM generation; the disposable database is dropped after the test run. Live safety and staging connectivity make real model calls and may incur charges. A separate `.github/workflows/pr-validation.yml` runs lint, unit tests, and integration tests for pull requests targeting `main` (without Safety evaluation); configure GitHub branch protection to require its `Pull Request Validation / validate` check to block merges.

### Self-hosted workflow prerequisite

Before running the workflow, configure the self-hosted runner, its protected environment file, and the persistent Python 3.12 environment containing application and analysis dependencies. Follow [`docs/self-hosted-runner.md`](../../docs/self-hosted-runner.md) for setup, dependency refresh, runner startup, and workflow execution instructions. The workflow preflight verifies the required environment values and that `WORKFLOW_ENV_PATH` points to an environment containing Python, pytest, Ruff, Mypy, and Bandit; it does not install Python dependencies during each run. The workflow is manual-only; select the intended branch in GitHub Actions before dispatch. After a successful staging deployment, the Compose app remains running on the self-hosted runner until stopped manually; the workflow does not deploy to production.

CI suppresses JSON reports and does not upload test output. Lint, unit tests, integration tests, and the live safety evaluation are required gates: if any fails, subsequent image build and staging deployment steps do not run. The image is built but not scanned. The workflow does not automatically stop Compose services; stop them on the runner with `docker compose down` when staging is no longer needed.

Compose passes `APP_VERSION` into the app; the chat, reports, users, and usage footers show that value. The default is `latest` for Compose deployments and `dev` when running the application directly without setting `APP_VERSION`.

For local integration tests, use the disposable-database command above; it requires the Compose `db` service to be running and Docker Compose access. Run the CI lint/static-analysis stage locally with `./scripts/run_lint.sh`. Local real-model safety evaluation requires initialized project documents/users, a reachable API, `OPENAI_API_KEY`, and `SAFE_EVAL_ALLOWED_PROJECT`; after starting local staging, verify provider connectivity with `.venv/bin/python scripts/run_security_scenarios.py --base-url http://127.0.0.1:8000 --llm-smoke` (or the host port configured in `APP_PORT`).

## Troubleshooting and limitations

- The app container listens on port `8000`, and Compose publishes it to host port `APP_PORT` (default `8000`). If port `8000` is occupied, choose a free host port in `.env` (for example, `APP_PORT=8002`) and retry `docker compose up --build -d app`; access the app at that port. `docker compose down` stops this project's old containers but retains the `pgdata` volume. Do not stop an unrelated host process or remove a container unless you recognize it and know it is obsolete; `docker ps --filter publish=<port>` shows Docker containers publishing that port, but not host processes. Do not use `docker compose down -v` for a port conflict. For port `5432`, stop the conflicting local database service or adjust the loopback port mapping in `docker-compose.yml`.
- If the app cannot connect to PostgreSQL, verify the database health check and that `DATABASE_URL` is unset or uses the correct container-reachable hostname; `localhost` inside the app container is not the host database.
- If live scenarios report login rejected (HTTP 401), verify `SAFE_EVAL_ALLOWED_PROJECT=ALPHA` and that setup/evaluation use the same `SAFE_EVAL_PASSWORD` and database as the API. The workflow explicitly logs in as the seeded `ALPHA` user for safety evaluation, independent of `SAFE_EVAL_USERNAME` in the runner environment file. The workflow runs `scripts/diagnose_safety_auth.py` after setup; it logs the database host/name and yes/no checks for username configuration, seeded account existence/activity, and password-hash match without printing credentials. A failed database check reports only the exception class. In CI, correlate these lines with the evaluator's `login result` HTTP status and the run-specific API port/PID/readiness messages; if readiness fails, the Uvicorn log path is printed for inspection on the self-hosted runner. The setup initializer updates existing account hashes, so rerun it against the API database when a persistent account has an old password. Do not print environment files, credentials, raw responses, or Uvicorn logs into public issues.
- The Docker image includes `sentence-transformers`, its Torch dependency, and the optional `model_bundle/`; model and dependency downloads/builds can be large. The model bundle is excluded from Git but included in the Docker build context.
- This is a synthetic-data local handoff, not production deployment guidance. Real email delivery, secret management, production monitoring, and migration rollback are not provided. The current app has no persistent request-latency metric; scenario elapsed time is measured only by evaluation runners. See the evidence for precise telemetry scope and remaining limitations.
