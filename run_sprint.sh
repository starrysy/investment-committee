#!/usr/bin/env bash
set -euo pipefail

echo "Running coding sprint..."
claude -p "$(cat SUPERVISOR.md)" \
  --model haiku \
  --dangerously-skip-permissions \
  --add-dir .

echo "Running tests..."
uv run pytest -q || true

echo "Generating sample reports..."
uv run python main.py NDX

echo "Generating next sprint TODO..."
claude -p "$(cat SPRINT_REVIEWER.md)" \
  --model haiku \
  --dangerously-skip-permissions \
  --add-dir .

echo "Next TODO generated at TODO.next.md"
