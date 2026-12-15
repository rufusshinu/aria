# Test results (12 December 2026, Linux, Python 3.13)

| Suite | Result |
|---|---|
| API tests on SQLite (15 Dec, after the forwarding-proxy change) | 27 passed |
| Same tests on PostgreSQL 16 + pgvector | 26 passed |
| Alembic schema drift check (SQLite) | no differences |
| Browser journeys in Chromium (desktop, plus 390 px phone width) | all 12 passed |

```sh
cd backend
python -m pip install -r requirements-dev.txt
python -m pytest
playwright install chromium && python tests/e2e.py
```
For PostgreSQL set `TEST_DATABASE_URL` to an **empty throwaway database**: the tests drop its tables.

**Covered:** registration, login, rate limit, password hashing, cross-user isolation, cross-origin blocking,
validation, all four permission levels, approve and undo, day planning without double booking, reminders,
memory learning and conflicts, sensitive memory, encryption at rest, onboarding, progress, PDF, export,
account deletion, both AI request formats, consent, and fallback when the provider is down.

**Found by testing and fixed:** "I study best from 9am" was saved as a subject; approving an old plan could
book tasks twice; the pulsing voice button moved while being clicked.

**Not tested**
- A real AI provider (no key was available). A stand-in server was used.
- A real microphone and speaker. The browser speech engine was simulated.
- Windows, macOS, Android, iOS, Safari, Firefox, Edge. `run.bat` has not been run.
- Installing as an app, desktop notifications, load and performance. No independent security audit.
