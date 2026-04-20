#!/usr/bin/env bash
set -euo pipefail

ROOT="/home/shared/dev/procedura_shell"
PYTHON="${PYTHON:-/home/shared/dev/.venv/bin/python}"
TARGET_URL="${PROCEDURA_SHELL_TARGET:-ws://127.0.0.1:32000/}"

cd "$ROOT"
args=("$TARGET_URL" "$@")
if [[ -n "${PROCEDURA_SHELL_TOKEN:-}" ]]; then
  args+=(--token "$PROCEDURA_SHELL_TOKEN")
fi

exec "$PYTHON" -m procedura_shell "${args[@]}"
