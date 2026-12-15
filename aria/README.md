# ARIA: Personal AI Operating System
*One AI. Your Entire Life. In Sync.*

Version 0.5: a working first release. See [what is and isn't built](docs/COMPLETION_REPORT.md).

## Run it
You need **Python 3.10 or newer** and an internet connection for the first start (to download libraries).

| System | Command |
|---|---|
| Windows | double-click `run.bat` |
| macOS / Linux | `./run.sh` |

Then open **http://127.0.0.1:8000** and create an account. API documentation is at `/docs`.

## Connect an AI model
Without this, ARIA runs in **offline mode**: commands, planning and memory work, open conversation doesn't.

1. Edit `backend/.env` (created on first start) using one block below.
2. Restart ARIA.
3. In the app, open **Settings** and turn on **Use external AI**.

```ini
# Google Gemini (OpenAI-compatible endpoint)
AI_PROVIDER=openai
AI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
AI_MODEL=gemini-3.8-flash
AI_API_KEY=your-key

# Groq
AI_PROVIDER=openai
AI_BASE_URL=https://api.groq.com/openai/v1
AI_MODEL=a-model-id-from-your-groq-console
AI_API_KEY=your-key

# Claude
AI_PROVIDER=anthropic
AI_MODEL=claude-sonnet-5-5
AI_API_KEY=your-key

# Ollama, running on your own computer (data stays local)
AI_PROVIDER=openai
AI_BASE_URL=http://localhost:11434/v1
AI_MODEL=a-model-you-pulled-that-supports-tools
```
Check each service's current pricing, free limits and model names before relying on them.
**None of these has been tested against the real service yet**: the two request formats were tested against a stand-in server.

## PostgreSQL + pgvector (optional)
SQLite is the default and needs no setup. For PostgreSQL with the pgvector extension installed:

```sh
cd backend
.venv/bin/python -m pip install -r requirements-postgres.txt   # Windows: .venv\Scripts\python
# in .env:
# DATABASE_URL=postgresql+psycopg://user:password@localhost:5432/aria
```
The database user must be allowed to run `CREATE EXTENSION vector` the first time. Migrations run at startup.

## Phones
The app is installable ("Add to Home screen"). To reach it from a phone, host it behind **HTTPS** and set
`COOKIE_SECURE=1`. Over plain HTTP on a local network, pages work but the microphone and installation don't.

## Back up
Keep `backend/data/` safe. It holds the database (SQLite) and `secret.key`; encrypted entries can't be read without the key.

## Documentation
- [Architecture and database](docs/ARCHITECTURE.md)
- [Completion report, limitations, next steps](docs/COMPLETION_REPORT.md)
- [Test results](docs/TESTING.md)
- [Demonstration script](docs/DEMO.md)
