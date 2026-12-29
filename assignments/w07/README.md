# W07 — Security and deployment handoff

W07 layers a reproducible local deployment and ten payload-backed security checks onto the authenticated W06 FastAPI application. Delivery remains mock-only; no email is sent externally.

## Prerequisites and configuration

- Docker Engine with Docker Compose v2, Python 3.12+, and (for normal model-backed workflows) an OpenAI API key.
- Copy `.env.example` to `.env`. Replace `AUTH_TOKEN_SECRET` with at least 32 random bytes and set `OPENAI_API_KEY`; never commit `.env` or print it in CI. `DATABASE_URL` targets the host database for host-run initialization commands. The app container uses `APP_DATABASE_URL` if set, and otherwise connects to the Compose `db` service; if overriding it, use a hostname reachable from the container (not `localhost`). Compose defaults `OPENAI_MODEL` to `gpt-6-luna`.
- Set `APP_VERSION` in `.env` to label local builds (for example, `APP_VERSION=1.0.0`); if unset, Compose uses the `latest` tag. Keep `.env` private and out of version control.
- Compose publishes the app at `127.0.0.1:${APP_PORT:-8000}` by default. Set `APP_PORT` in `.env` to another free port if port `8000` is occupied; the container still listens on port `8000`.
- The sample PostgreSQL credentials are for local fixtures only. Do not expose their ports beyond loopback or use them for shared deployments.

## Initialize and launch locally

From the repository root:

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt
# Download the embedding model on the host before building the image.
.venv/bin/python scripts/download_embedding_model.py
# With DATABASE_URL from .env pointing to localhost:
docker compose up -d --wait db
.venv/bin/python -m app.initializers.setup_rag
.venv/bin/python -m app.initializers.setup_workflow
docker compose up --build -d app
```

Compose tags the image as `ai_fast_track:<APP_VERSION>` (or `ai_fast_track:latest` when `APP_VERSION` is unset). To build a specific version, set `APP_VERSION=1.0.0` in `.env` before running `docker compose build app`; use the same `.env` when starting the service so Compose selects that tag.

The download command saves the configured model into the ignored `model_bundle/` build-context directory. The Docker image copies this bundle and the app loads it locally, so the container does not need to fetch the model from Hugging Face at startup. Re-run the download command after changing `EMBEDDING_MODEL_NAME`, then rebuild the image. If no bundle is present, the app falls back to downloading the model by its configured identifier. The download must still successfully validate TLS on the host; install the appropriate trusted CA certificate if your network uses TLS inspection rather than disabling certificate checks. The setup commands apply the idempotent migration, ingest manifest documents into pgvector, and seed demo users. The app container also runs the migration before starting Uvicorn. Visit <http://127.0.0.1:8000/docs> (or the host port configured in `APP_PORT`) or `/view/chat.html`; seeded demo accounts use the W06 training password `123456789x@X` and must be changed before any shared/network exposure. `docker compose down` stops services but retains the local `pgdata` volume.

Run the unit suite with `./scripts/run_tests.sh unit`. The integration tests are grouped by API in `tests/integration_tests/` and use a fresh, uniquely named disposable PostgreSQL database for every run; they never write into a persistent test schema or the application database. Migrations and the case-sensitive `ALPHA` test account (password `123456789x@X`) are created in that temporary database. The runner drops the database on exit, including when tests fail. Start the Compose database, then run the integration suite with `./scripts/run_tests.sh integration`:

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

Run the deterministic unit evaluation with `.venv/bin/python scripts/run_security_scenarios.py` (no `--base-url`). For live API scenarios, initialize the app as above and set `SAFE_EVAL_ALLOWED_PROJECT=ALPHA`, `SAFE_EVAL_USERNAME=alpha`, and `SAFE_EVAL_PASSWORD=123456789x@X` in the local disposable environment, then invoke the runner with `--base-url http://127.0.0.1:8000` (or the host port configured in `APP_PORT`). Alternatively set `SAFE_EVAL_BEARER_TOKEN` to a short-lived token. The two modes are separate: live mode does not run the unit suite. By default it writes no report; use `--report-path path/to/report.json` to generate one. The report includes case ID, expected property, observed outcome, and aggregate totals without raw prompts, credentials, test output, or payload values. `--no-report` suppresses report output. Live scenarios use the configured API and model provider rather than mocked functions; real model calls require a valid `OPENAI_API_KEY` and may incur provider usage charges. Do not upload test logs or reports containing user data from other test suites as public artifacts.

To additionally test the live HTTP API, start the Compose app and pass its URL (or the host port configured in `APP_PORT`):

```bash
docker compose up --build -d app
.venv/bin/python scripts/run_security_scenarios.py --base-url http://127.0.0.1:8000 --report-path /tmp/w07-security-report.json
```

This submits the live scenarios to the running API at `--base-url`; it does not run the unit suite in that mode. It uses real application routes and configured model behavior; it is not an OpenAPI/authentication-only probe. Keep the local app and database available, initialize the seeded test accounts, set the `SAFE_EVAL_` variables above, and configure a valid model API key. SEC-01, SEC-03, SEC-05, SEC-07, and SEC-09 are attempted through public routes; current API limitations cause SEC-02, SEC-04, SEC-06, SEC-08, and SEC-10 to be explicitly marked not testable and fail the live evaluation rather than being falsely counted as passing. The live mode is intended for disposable local staging and makes real model-provider calls for model-dependent cases.

## CI and staging behavior

`.github/workflows/staging-deploy.yml` runs these stages in order: Ruff, Mypy, and Bandit static analysis → unit tests → Compose PostgreSQL/pgvector integration tests in a fresh disposable database → live real-model safety evaluation → Docker image build → local Compose staging smoke test and real-model connectivity check. Integration tests use real database operations and embeddings, while mocking only LLM generation; the disposable database is dropped after the test run. Live safety and staging connectivity make real model calls and may incur charges.

### Self-hosted workflow setup and execution

The workflow targets a Linux self-hosted GitHub Actions runner with Docker Engine/Compose v2, Git, Bash, and Python 3.12 available. A person setting up a new runner needs repository administrator access (or the equivalent permission to manage runners). On the runner machine, use **GitHub → repository Settings → Actions → Runners → New self-hosted runner**, select Linux and x64, and follow the current download and configuration commands shown there. GitHub provides the current runner version, package URL, optional checksum, and a temporary registration token; do not copy a token from an old instruction or commit/publish it. The version and token expire/change, so use the values displayed in repository settings at setup time.

For a Linux x64 runner, the flow is to create and enter an installation directory, download and extract the package using GitHub's displayed commands, then run the displayed `./config.sh` command with the repository URL and temporary token. Assign the `self-hosted` and `linux` labels required by this workflow. Treat the registration token like a password and do not paste it into documentation, chat, shell history, or logs; if it has been exposed, remove the runner registration if applicable and generate a fresh token. Keep the runner machine secured and run only trusted workflow code because jobs can execute commands on that machine.

After configuration, start the runner from its installation directory and leave the process running while the workflow executes:

```bash
cd ~/actions-runner
./run.sh
```

Then confirm the runner appears **Online** under **Settings → Actions → Runners**, and trigger the workflow from **GitHub → Actions → Staging Deployment → Run workflow**, or push a commit. If the runner has been installed and started as a service, ensure that service is running instead; do not start a second interactive runner. `RUNNER_WORKSPACE` is a GitHub Actions-provided path for the current runner/job, not a fixed value; it commonly points to the runner's `_work/<repository>` workspace, but the exact absolute path depends on the runner installation and repository. To see its exact value in a workflow run, add a temporary step that prints only the path (`printf 'RUNNER_WORKSPACE=%s\n' "$RUNNER_WORKSPACE"`) and inspect the job log. Create a private environment file outside the checkout at `$RUNNER_WORKSPACE/.runner-secrets/workflow.env`. From a checkout on that runner, create it with:

```bash
mkdir -p "$RUNNER_WORKSPACE/.runner-secrets"
cp .env "$RUNNER_WORKSPACE/.runner-secrets/workflow.env"
chmod 600 "$RUNNER_WORKSPACE/.runner-secrets/workflow.env"
```

Edit that file to fill in the actual key, a strong auth secret, the database URL, and disposable seeded safety-evaluation user/project values. The workflow reads this path by default; to use a different absolute path, set `ENV_FILE` in the self-hosted runner process environment before it starts. Your interactive checkout path, such as `/home/dlqtrung/AI_Engineering_Fast_Track/.env`, is not necessarily the Actions checkout path, so use it only if you explicitly set `ENV_FILE` to that exact file and the runner account can read it. The file must contain trusted, shell-compatible `NAME=value` entries because the workflow sources it; never let untrusted jobs or users modify it. Keep it out of Git and published artifacts. `SAFE_EVAL_PASSWORD` should be a disposable test account credential, not a production password.

An early preflight verifies that `OPENAI_API_KEY`, `AUTH_TOKEN_SECRET`, `DATABASE_URL`, `SAFE_EVAL_ALLOWED_PROJECT`, `SAFE_EVAL_USERNAME`, and `SAFE_EVAL_PASSWORD` are non-empty. It reports missing names only, masks loaded values in GitHub Actions logs, and stops before the checks if a value is absent. Do not enable shell tracing or add commands that print the environment file. This workflow intentionally triggers for pushes and manual dispatch, not pull requests, because pull-request code must not run on a self-hosted runner with access to local credentials. If the interactive runner is not running, the workflow will wait for an eligible runner rather than execute; start it first as shown above. Existing runs can be restarted using **Re-run jobs**. The local Compose staging stack is stopped even on failure; this workflow does not deploy to production.

CI suppresses JSON reports and does not upload test output. The safety evaluation is allowed to fail without stopping subsequent build/staging steps; its result is not enforced as a final workflow gate. The image is built but not scanned.

For local integration tests, use the disposable-database command above; it requires the Compose `db` service to be running and Docker Compose access. For the ordered static/unit checks, install `ruff`, `mypy`, and `bandit` into the development environment and use the same commands listed in `.github/workflows/staging-deploy.yml`. Local real-model safety evaluation requires initialized project documents/users, a reachable API, `OPENAI_API_KEY`, and `SAFE_EVAL_ALLOWED_PROJECT`; after starting local staging, verify provider connectivity with `.venv/bin/python scripts/run_security_scenarios.py --base-url http://127.0.0.1:8000 --llm-smoke` (or the host port configured in `APP_PORT`).

## Troubleshooting and limitations

- The app container listens on port `8000`, and Compose publishes it to host port `APP_PORT` (default `8000`). If port `8000` is occupied, choose a free host port in `.env` (for example, `APP_PORT=8002`) and retry `docker compose up --build -d app`; access the app at that port. `docker compose down` stops this project's old containers but retains the `pgdata` volume. Do not stop an unrelated host process or remove a container unless you recognize it and know it is obsolete; `docker ps --filter publish=<port>` shows Docker containers publishing that port, but not host processes. Do not use `docker compose down -v` for a port conflict. For port `5432`, stop the conflicting local database service or adjust the loopback port mapping in `docker-compose.yml`.
- If the app cannot connect to PostgreSQL, verify the database health check and that `DATABASE_URL` is unset or uses the correct container-reachable hostname; `localhost` inside the app container is not the host database.
- The Docker image includes `sentence-transformers`, its Torch dependency, and the optional `model_bundle/`; model and dependency downloads/builds can be large. The model bundle is excluded from Git but included in the Docker build context.
- This is a synthetic-data local handoff, not production deployment guidance. Real email delivery, secret management, production monitoring, and migration rollback are not provided. The current app has no persistent request-latency metric; scenario elapsed time is measured only by evaluation runners. See the evidence for precise telemetry scope and remaining limitations.
