#!/usr/bin/env bash

set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PYTHON:-${PROJECT_ROOT}/.venv/bin/python}"
if [[ ! -x "${PYTHON}" ]]; then
    PYTHON="python"
fi

BASE_DATABASE_URL="${DATABASE_URL:-postgresql://training:training@localhost:5432/aibootcamp}"
DATABASE_NAME="aibootcamp_integration_$$"
INTEGRATION_DATABASE_URL="${BASE_DATABASE_URL%/*}/${DATABASE_NAME}"

cd "${PROJECT_ROOT}"
docker compose exec -T db psql -v ON_ERROR_STOP=1 -U training -d aibootcamp \
    -c "CREATE DATABASE ${DATABASE_NAME} OWNER training"

cleanup() {
    docker compose exec -T db psql -v ON_ERROR_STOP=1 -U training -d aibootcamp \
        -c "DROP DATABASE IF EXISTS ${DATABASE_NAME} WITH (FORCE)" >/dev/null
}
trap cleanup EXIT

export DATABASE_URL="${INTEGRATION_DATABASE_URL}"
export SAFE_EVAL_RUN_INTEGRATION=1
"${PYTHON}" -m pytest -q tests/integration_tests "$@"
