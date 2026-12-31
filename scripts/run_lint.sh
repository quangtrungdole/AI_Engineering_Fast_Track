#!/usr/bin/env bash

set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${PROJECT_ROOT}"

resolve_tool() {
    local tool="$1"
    if command -v "${tool}" >/dev/null 2>&1; then
        command -v "${tool}"
    elif [[ -x ".venv/bin/${tool}" ]]; then
        printf '%s\n' ".venv/bin/${tool}"
    else
        printf 'Missing lint tool: %s. Install it in the active environment or .venv.\n' "${tool}" >&2
        exit 127
    fi
}

RUFF="$(resolve_tool ruff)"
MYPY="$(resolve_tool mypy)"
BANDIT="$(resolve_tool bandit)"

"${RUFF}" check app tests scripts
"${MYPY}" app --ignore-missing-imports --follow-imports=skip
"${BANDIT}" -q -r app -ll
