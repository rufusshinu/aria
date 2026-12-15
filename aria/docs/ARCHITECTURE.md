# Architecture

```
Browser (installable web app: HTML, CSS, ES modules; speech via browser APIs)
   |  JSON over HTTP, HttpOnly session cookie
FastAPI  --  routers: auth | assistant | planning
   |-- assistant.py  builds context, picks engine (external AI or offline commands)
   |-- actions.py    validates every action, applies permission level, logs, undoes
   |-- memory.py     extraction, conflicts, sensitivity, retrieval
   |-- planner.py    deterministic day planner
   |-- ai.py         provider adapters (Anthropic, OpenAI-compatible)
SQLAlchemy + Alembic  ->  SQLite (default) or PostgreSQL + pgvector
```

## Decisions that differ from the brief
| Brief | Built | Why |
|---|---|---|
| Flutter | Installable web app, no build step | The Flutter SDK could not be downloaded in the build environment. The API is separate, so a Flutter client can be added later. |
| PostgreSQL only | SQLite by default, PostgreSQL supported | Runs on a student laptop with no database server. Both are tested. |
| Semantic memory | Hashed word/trigram vectors | Private, free and offline. It matches wording, **not meaning**. A real embedding model is a next step. |
| Redis + job scheduler | None | Reminders are checked by the open app. A scheduler is needed for notifications when the app is closed. |
| Object storage | None | There is no file upload yet. |

## Request flow for chat
1. Lasting facts are extracted locally (if "Remember things I say" is on).
2. If a provider is configured **and** the user consented, it receives the system prompt (name, local time,
   non-sensitive memories, open tasks, today's timetable), the last 12 messages and the tool list.
   Otherwise the offline command engine handles the message. Provider errors fall back to offline.
3. Every requested action is validated against a schema, then handled by permission level:
   1 observe (nothing), 2 suggest, 3 prepare for approval (default), 4 execute.
4. The result is recorded in the action history. Executed actions can be undone.

All actions the assistant can take are reversible records inside ARIA. It has no tool that sends, pays or deletes.
A sensitive "remember" is run at once if the user has allowed sensitive memory, so no readable copy waits in a queue.

## Database
Every table except `users` has `user_id` with cascading delete, so deleting an account removes everything.

| Table | Holds |
|---|---|
| users | account, scrypt password hash, time zone, settings and permissions |
| auth_sessions | SHA-256 hashes of session tokens, expiry |
| memories | fact, category, key, confidence (confirmed/assumed), status (active/superseded), source, vector |
| conversations, messages | chat history (message text encrypted) |
| goals, tasks, events, reminders | planning (events are the timetable and calendar) |
| habits, habit_logs | habit tracking |
| records | water, sleep, exercise, food, journal, medication, expense, income, saving (notes encrypted) |
| actions | assistant action history and audit log |

The schema is in `backend/migrations/versions/0001_initial_schema.py`. Not yet modelled, because their
features aren't built: businesses, documents, integrations, automation rules, stored reports.

## Security
- Passwords: scrypt with a per-user salt. Sessions: random tokens, stored hashed, expire in 14 days, revocable.
- Every query is scoped to the signed-in user. Request bodies reject unknown fields.
- CSRF: SameSite=Strict cookie plus an Origin check. Content Security Policy; all user text is rendered as text.
- Login is limited to 5 failures per 5 minutes per address and email (in memory, resets on restart).
- Encrypted with Fernet: chat text, sensitive memories, record notes. **Not** encrypted: tasks, events,
  reminders, goals, ordinary memories, conversation titles, action summaries, amounts.
- Sensitive detection is keyword-based and will miss things. Passwords, PINs and card numbers are refused
  as memories and messages containing them aren't sent to a provider; this detection is also pattern-based.
- AI keys live only in the server's environment. The browser never sees them.
