#!/usr/bin/env bash
set -euo pipefail

ROOT="/home/shared/dev/procedura_shell"
VENV="/home/shared/dev/procedura_shell/.venv"
TARGET_URL='https://spark.scorchednebraska.com/sn/?slug=a1fb53cc27bd&ctl=wss%3A%2F%2Fspark.scorchednebraska.com%3A33000%2F'

cd "$ROOT"
exec "$VENV/bin/procedura_shell" "$TARGET_URL"
