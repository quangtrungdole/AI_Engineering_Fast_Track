# Self-hosted GitHub Actions runner prerequisite

The W07 workflow requires a Linux x64 self-hosted GitHub Actions runner with Docker Engine, Docker Compose v2, Git, Bash, and Python 3.12. It also requires a **persistent Python virtual environment** configured for that runner. Complete this setup before triggering `.github/workflows/staging-deploy.yml`.

## Register and start the runner

A person setting up a new runner needs repository administrator access (or equivalent runner-management permission). Open **GitHub → repository Settings → Actions → Runners → New self-hosted runner**, select Linux and x64, and follow the current package download, checksum, and configuration commands shown there. GitHub's runner version and temporary registration token change; never copy a token from old instructions or publish it. Assign the `self-hosted` and `linux` labels required by the workflow, secure the machine, and run only trusted workflow code because jobs can execute commands on the runner.

For example, after configuring the runner, start it from its installation directory and keep it running:

```bash
cd ~/actions-runner
./run.sh
```

Confirm it appears **Online** under **Settings → Actions → Runners** before manually starting staging deployment. In **GitHub → Actions → Staging Deployment → Run workflow**, use the branch dropdown to select the branch containing the workflow code, then enter the application branch to deploy in the separate `deploy_branch` input (default `main`). The workflow checks out `deploy_branch` for the app, while the workflow definition continues running from the selected workflow branch. If the runner is installed as a service, ensure that service is running instead; do not start a second interactive runner. If no eligible runner is online, GitHub queues the job.

## Set up the persistent Python environment

Create a virtual environment as the same Linux user that runs the Actions runner, outside the repository checkout. Use Python 3.12, matching the workflow. Choose a stable, runner-user-owned path; the following is an example:

```bash
mkdir -p ~/venvs
python3.12 -m venv ~/venvs/ai-fast-track
~/venvs/ai-fast-track/bin/python -m pip install -r /path/to/AI_Engineering_Fast_Track/requirements.txt ruff mypy bandit
```

Replace `/path/to/AI_Engineering_Fast_Track` with the repository checkout path on the runner. The workflow does not install or update Python packages on each run. Instead, it reads `WORKFLOW_ENV_PATH` from the protected runner environment file, checks that its Python interpreter and `pytest`, `ruff`, `mypy`, and `bandit` executables exist, and adds its `bin` directory to `PATH` for the job.

When `requirements.txt` changes, or when Python/development-tool dependencies need updating, update this environment deliberately while no workflow is using it:

```bash
~/venvs/ai-fast-track/bin/python -m pip install -r /path/to/AI_Engineering_Fast_Track/requirements.txt ruff mypy bandit
```

If the runner's Python 3.12 installation changes or the environment becomes inconsistent, recreate the virtual environment with the commands above. Do not update a shared environment concurrently with a workflow. Keep it owned and writable only by the runner account; it is not a place for credentials. This setup speeds repeated runs by reusing installed packages, but makes dependency refresh and runner maintenance the operator's responsibility.

## Configure protected workflow values

`RUNNER_WORKSPACE` is supplied by GitHub Actions and varies with runner installation and repository. The workflow prints its value in the **Load and validate runner environment** step, so you can use that log entry to identify the workspace path. The default protected environment file location is `$RUNNER_WORKSPACE/.runner-secrets/workflow.env`. Create and restrict it from a runner job/workspace, or set `ENV_FILE` in the runner process environment before starting the runner if you need a different absolute path:

```bash
mkdir -p "$RUNNER_WORKSPACE/.runner-secrets"
cp path_to_env_file "$RUNNER_WORKSPACE/.runner-secrets/workflow.env"
chmod 600 "$RUNNER_WORKSPACE/.runner-secrets/workflow.env"
```

The file must contain trusted, shell-compatible `NAME=value` entries. Include these values (do not publish or log their contents):

```dotenv
OPENAI_API_KEY=...
AUTH_TOKEN_SECRET=...
DATABASE_URL=...
SAFE_EVAL_ALLOWED_PROJECT=...
SAFE_EVAL_USERNAME=ALPHA
SAFE_EVAL_PASSWORD=...
WORKFLOW_ENV_PATH=/home/runner-user/venvs/ai-fast-track
# Optional; defaults to 8000
APP_PORT=8000
# Optional; defaults to latest
APP_VERSION=1.0.0
```

Set `WORKFLOW_ENV_PATH` to the absolute path used when creating the virtual environment. Use a strong authentication secret and disposable safety-evaluation credentials. The workflow masks loaded values and reports missing variable names only; do not enable shell tracing or add commands that print the file. Keep it outside Git and published artifacts, and do not allow untrusted jobs/users to modify it.

`APP_VERSION` is optional but is passed from this protected file to every subsequent workflow step. When set, the image is built and deployed with the same `ai_fast_track:<APP_VERSION>` tag; when unset, the workflow explicitly uses `ai_fast_track:latest`.

The safety-evaluation step uses the seeded `ALPHA` account explicitly, regardless of the value in this file, because `app.initializers.setup_workflow` seeds the fixed demo accounts (`ALPHA`, `BETA`, `GAMMA`, and `admin`). Set `SAFE_EVAL_ALLOWED_PROJECT=ALPHA` as well so the evaluation's project scope matches that account. `APP_PORT` is optional and selects the host port for local staging; the workflow uses `8000` when it is unset.

## Run and maintain the workflow

After the runner is online and its persistent environment and protected values are ready, open **GitHub → Actions → Staging Deployment → Run workflow**, select the workflow-code branch in the selector, enter the desired app branch in `deploy_branch`, and start the run. Staging is manually triggered only; it does not deploy automatically on pushes or pull requests. Existing runs can be restarted with **Re-run jobs**. The workflow runs real-model evaluation and connectivity checks, which can incur provider charges. On successful final verification, local Compose staging remains running until manually stopped; if final verification fails, the workflow stops the app container. It does not deploy to production.

Pull requests targeting `main` run `.github/workflows/pr-validation.yml` on open, new commits (pushes to the PR branch), and reopen events. The workflow runs lint/static analysis, unit tests, then integration tests; a failed check fails the required workflow check. To prevent merging until it passes, a repository administrator must add **Pull Request Validation / validate** as a required status check in the `main` branch protection rule or ruleset. Verify the exact check name in a completed PR run; branch protection is a GitHub repository setting and is not configured by the workflow file.