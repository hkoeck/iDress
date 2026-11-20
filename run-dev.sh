#!/usr/bin/env bash
# Entwicklungsserver für den iDress-Draft. Kein Container nötig.
set -euo pipefail
cd "$(dirname "$0")"
exec .venv/bin/uvicorn app.main:app --reload --host 0.0.0.0 --port 8099
