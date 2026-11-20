#!/usr/bin/env bash
# Development server for the iDress draft. No container needed.
# Local secrets (GEMINI_API_KEY, ...) come from .env.local (gitignored, mode 600).
set -euo pipefail
cd "$(dirname "$0")"
if [[ -f .env.local ]]; then
  set -a
  source .env.local
  set +a
fi
exec .venv/bin/uvicorn app.main:app --reload --host 0.0.0.0 --port 8099
