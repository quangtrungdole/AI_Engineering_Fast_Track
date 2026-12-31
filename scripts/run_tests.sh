#!/usr/bin/env bash

set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PYTHON:-${PROJECT_ROOT}/.venv/bin/python}"

if [[ ! -x "${PYTHON}" ]]; then
    PYTHON="python"
fi

cd "${PROJECT_ROOT}"

if [[ $# -lt 1 ]]; then
    printf 'Usage: %s {unit|integration|all} [pytest-args...]\n' "$0" >&2
    exit 2
fi

TEST_MODE="$1"
shift

case "${TEST_MODE}" in
    unit)
        exec "${PYTHON}" -m pytest -q tests --ignore=tests/integration_tests "$@"
        ;;
    integration)
        exec bash "${PROJECT_ROOT}/scripts/run_integration_tests.sh" "$@"
        ;;
    all)
        "${PYTHON}" -m pytest -q tests --ignore=tests/integration_tests "$@"
        exec bash "${PROJECT_ROOT}/scripts/run_integration_tests.sh" "$@"
        ;;
    *)
        printf 'Unknown test mode: %s\nUsage: %s {unit|integration|all} [pytest-args...]\n' "$TEST_MODE" "$0" >&2
        exit 2
        ;;
esac
