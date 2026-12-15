#!/bin/sh
# Start ARIA on http://127.0.0.1:8000
set -e
cd "$(dirname "$0")/backend"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/python -m pip install -q -r requirements.txt
[ -f .env ] || cp .env.example .env
exec .venv/bin/python -m uvicorn app.main:app --port 8000
