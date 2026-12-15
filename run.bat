@echo off
rem Start ARIA on http://127.0.0.1:8000
cd /d "%~dp0backend"
if not exist .venv python -m venv .venv || goto :error
.venv\Scripts\python -m pip install -q -r requirements.txt || goto :error
if not exist .env copy .env.example .env >nul
echo ARIA is starting. Open http://127.0.0.1:8000
.venv\Scripts\python -m uvicorn app.main:app --port 8000
:error
pause
