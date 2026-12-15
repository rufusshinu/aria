import json
import threading
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.main import app
from app.models import Memory, Record, Reminder, User, utcnow
from app.timeutil import parse_when


def say(client, text, **extra):
    r = client.post("/api/chat", json={"message": text, **extra})
    assert r.status_code == 200, r.text
    return r.json()["message"]


def approve(client, message):
    for a in message["actions"]:
        r = client.post(f"/api/actions/{a['id']}/approve")
        assert r.json()["status"] == "executed", r.text


def test_auth_and_password_hashing(user):
    email = user.get("/api/me").json()["email"]
    with SessionLocal() as db:
        stored = db.query(User).filter_by(email=email).one().password_hash
    assert stored.startswith("scrypt$") and "correct-horse" not in stored
    assert TestClient(app).get("/api/me").status_code == 401
    assert user.post("/api/auth/logout").status_code == 200
    assert user.get("/api/me").status_code == 401
    assert user.post("/api/auth/login", json={"email": email, "password": "wrong-password"}).status_code == 401
    assert user.post("/api/auth/login", json={"email": email, "password": "correct-horse"}).status_code == 200


def test_login_rate_limit(user):
    email = user.get("/api/me").json()["email"]
    codes = [user.post("/api/auth/login", json={"email": email, "password": "nope-nope"}).status_code for _ in range(6)]
    assert codes == [401] * 5 + [429]


def test_cross_origin_write_is_blocked(user):
    r = user.post("/api/tasks", json={"title": "x"}, headers={"origin": "https://evil.example"})
    assert r.status_code == 403


def test_write_through_a_forwarding_proxy_is_allowed(user):
    headers = {"origin": "https://name-8000.app.github.dev", "x-forwarded-host": "name-8000.app.github.dev"}
    assert user.post("/api/tasks", json={"title": "x"}, headers=headers).status_code == 201


def test_users_cannot_touch_each_others_data(make_user):
    a, b = make_user(), make_user()
    task = a.post("/api/tasks", json={"title": "private"}).json()
    goal = a.post("/api/goals", json={"title": "private goal"}).json()
    mem = a.post("/api/memories", json={"content": "Likes tea"}).json()
    conv = a.post("/api/chat", json={"message": "add task secret thing"}).json()
    assert b.get("/api/tasks").json() == []
    assert b.patch(f"/api/tasks/{task['id']}", json={"done": True}).status_code == 404
    assert b.delete(f"/api/tasks/{task['id']}").status_code == 404
    assert b.delete(f"/api/memories/{mem['id']}").status_code == 404
    assert b.get(f"/api/conversations/{conv['conversation_id']}").status_code == 404
    assert b.post(f"/api/actions/{conv['message']['actions'][0]['id']}/approve").status_code == 404
    assert b.post("/api/tasks", json={"title": "x", "goal_id": goal["id"]}).status_code == 422


def test_task_crud_and_validation(user):
    t = user.post("/api/tasks", json={"title": "Essay", "priority": 1}).json()
    done = user.patch(f"/api/tasks/{t['id']}", json={"done": True}).json()
    assert done["done"] and done["completed_at"]
    assert user.patch(f"/api/tasks/{t['id']}", json={"priority": 9}).status_code == 422
    assert user.patch(f"/api/tasks/{t['id']}", json={"user_id": 1}).status_code == 422
    assert user.post("/api/events", json={"title": "x", "date": "2030-01-01", "start": "10:00", "end": "09:00"}).status_code == 422
    assert user.delete(f"/api/tasks/{t['id']}").status_code == 204


def test_parse_when():
    now = datetime(2026, 12, 12, 14, 0)  # a Saturday
    assert parse_when("call mum tomorrow at 6pm", now)[0:2] == (date(2026, 12, 13), datetime(2000, 1, 1, 18).time())
    assert parse_when("stretch in 20 minutes", now)[1].strftime("%H:%M") == "14:20"
    assert parse_when("report on monday", now)[0] == date(2026, 12, 14)
    assert parse_when("exam on 5 jan", now)[0] == date(2027, 1, 5)
    assert parse_when("lunch at 1pm", now)[0] == date(2026, 12, 13)  # already passed today


def test_chat_prepares_then_executes_and_undoes(user):
    m = say(user, "remind me to call mum tomorrow at 6pm")
    assert m["actions"][0]["status"] == "pending" and user.get("/api/reminders").json() == []
    approve(user, m)
    assert user.get("/api/reminders").json()[0]["due_at"].endswith("18:00:00")
    aid = m["actions"][0]["id"]
    assert user.post(f"/api/actions/{aid}/approve").status_code == 409  # cannot run twice
    assert user.post(f"/api/actions/{aid}/undo").json()["status"] == "undone"
    assert user.get("/api/reminders").json() == []


@pytest.mark.parametrize("level,status,count", [(1, None, 0), (2, "suggested", 0), (3, "pending", 0), (4, "executed", 1)])
def test_permission_levels(make_user, level, status, count):
    client = make_user(level=level)
    m = say(client, "add task read chapter 3")
    assert [a["status"] for a in m["actions"]] == ([status] if status else [])
    assert len(client.get("/api/tasks").json()) == count


def test_organise_my_day(user):
    say(user, "I work from 9am to 5pm")
    tomorrow = (date.today() + timedelta(days=2)).isoformat()
    user.post("/api/events", json={"title": "Lecture", "date": tomorrow, "start": "09:00", "end": "11:00"})
    user.post("/api/tasks", json={"title": "Low", "priority": 3, "minutes": 60})
    user.post("/api/tasks", json={"title": "High", "priority": 1, "minutes": 60})
    user.post("/api/tasks", json={"title": "Huge", "priority": 2, "minutes": 600})
    plan = user.post(f"/api/schedule/plan?day={tomorrow}").json()
    assert [b["title"] for b in plan["blocks"]] == ["High", "Low"]
    assert plan["blocks"][0]["start"] == "11:00" and plan["unplaced"] == ["Huge"]
    assert user.post("/api/schedule/apply", json={"date": tomorrow, "blocks": plan["blocks"]}).status_code == 201
    assert len(user.get(f"/api/schedule?day={tomorrow}").json()["events"]) == 3
    assert user.post(f"/api/schedule/plan?day={tomorrow}").json()["blocks"] == []  # no double booking


def test_stale_plan_cannot_double_book(user):
    day = (date.today() + timedelta(days=3)).isoformat()
    user.post("/api/tasks", json={"title": "Only once"})
    blocks = user.post(f"/api/schedule/plan?day={day}").json()["blocks"]
    assert user.post("/api/schedule/apply", json={"date": day, "blocks": blocks}).status_code == 201
    assert user.post("/api/schedule/apply", json={"date": day, "blocks": blocks}).status_code == 422
    assert len(user.get(f"/api/schedule?day={day}").json()["events"]) == 1


def test_refusals_are_reported_honestly(make_user):
    m = say(make_user(), "remember that my salary is 50000")
    assert m["content"].startswith("I didn't do that.") and m["actions"] == []
    observer = make_user(level=1)
    assert "Observe only" in say(observer, "add task x")["content"]


def test_chat_text_is_encrypted_at_rest(user):
    say(user, "add task buy a notebook")
    with SessionLocal() as db:
        raw = db.connection().exec_driver_sql("SELECT content FROM messages ORDER BY id DESC LIMIT 2").fetchall()
    assert all(row[0].startswith("enc:") for row in raw)


def test_reminder_due_dismiss_repeat(user):
    r = user.post("/api/reminders", json={"text": "water", "due_at": "2020-01-01T08:00:00", "repeat": "daily"}).json()
    assert user.get("/api/reminders/due").json()[0]["id"] == r["id"]
    after = user.post(f"/api/reminders/{r['id']}/dismiss").json()
    assert after["due_at"].endswith("08:00:00") and not after["done"]
    assert user.get("/api/reminders/due").json() == []


def test_memory_learning_and_conflicts(user):
    say(user, "My name is Ravi. I wake up at 7am. I love cricket.")
    say(user, "I wake up at 6am")
    say(user, "Do I love football?")
    active = [m["content"] for m in user.get("/api/memories").json()]
    assert "Wakes up at 6am" in active and "Wakes up at 7am" not in active
    assert "Name: Ravi" in active and "Likes cricket" in active and not any("football" in a for a in active)
    history = user.get("/api/memories?history=true").json()
    assert any(m["status"] == "superseded" for m in history)
    assert user.get("/api/memories?q=cricket").json()[0]["content"] == "Likes cricket"


def test_study_habits_are_not_mistaken_for_a_subject():
    from app.memory import extract
    assert [f["key"] for f in extract("I study best from 9am to 11pm.")] == ["work_hours"]
    assert extract("I am studying computer science.")[0]["content"] == "Studying computer science"


def test_memory_off_and_sensitive_permission(make_user):
    off = make_user(remember=False)
    say(off, "I love chess")
    assert off.get("/api/memories").json() == []

    client = make_user(level=4)
    m = say(client, "I want to manage my diabetes")
    assert m["meta"]["learned"][0]["outcome"] == "needs_permission"
    assert client.get("/api/memories").json() == []
    client.patch("/api/settings", json={"allow_sensitive": True})
    say(client, "I want to manage my diabetes")
    item = client.get("/api/memories").json()[0]
    assert item["sensitive"] and "diabetes" in item["content"]
    with SessionLocal() as db:
        raw = db.get(Memory, item["id"])
        assert raw.content.startswith("enc:") and raw.embedding is None
    assert client.post("/api/memories", json={"content": "my password is hunter2"}).status_code == 422


def test_records_notes_encrypted(user):
    r = user.post("/api/records", json={"kind": "journal", "note": "felt calm"}).json()
    assert r["note"] == "felt calm"
    with SessionLocal() as db:
        assert db.get(Record, r["id"]).note.startswith("enc:")


def test_onboarding(user):
    assert len(user.get("/api/onboarding/questions").json()) == 6
    facts = user.post("/api/onboarding/preview", json={"answers": {
        "about": "My name is Sam. I'm a computer science student. I live in Pune.",
        "routine": "I study best from 6pm to 10pm."}}).json()["facts"]
    assert {"name", "occupation", "location", "work_hours"} <= {f["key"] for f in facts}
    assert user.get("/api/memories").json() == []  # preview stores nothing
    user.post("/api/onboarding/confirm", json={"facts": [{k: f[k] for k in ("content", "category", "key")} for f in facts]})
    assert user.get("/api/me").json()["onboarded"]
    assert len(user.get("/api/memories").json()) == len(facts)


def test_progress_dashboard_report_export(user):
    goal = user.post("/api/goals", json={"title": "Finals"}).json()
    t = user.post("/api/tasks", json={"title": "a", "goal_id": goal["id"]}).json()
    user.post("/api/tasks", json={"title": "b", "goal_id": goal["id"]})
    user.patch(f"/api/tasks/{t['id']}", json={"done": True})
    habit = user.post("/api/habits", json={"name": "Walk"}).json()
    user.post(f"/api/habits/{habit['id']}/toggle")
    user.post("/api/records", json={"kind": "expense", "value": 250, "category": "food"})
    p = user.get("/api/progress").json()
    assert p["goals"][0]["progress"] == 50 and p["done_week"] == 1 and p["habits"][0]["streak"] == 1
    assert p["spent"] == 250
    assert user.get("/api/dashboard").status_code == 200
    assert user.get("/api/reports/weekly.pdf").content.startswith(b"%PDF")
    export = user.get("/api/export").json()
    assert export["tasks"] and "password_hash" not in json.dumps(export)


def test_account_deletion_cascades(user):
    uid = user.get("/api/me").json()["id"]
    say(user, "remind me to test in 2 hours")
    user.post("/api/memories", json={"content": "Likes tea"})
    assert user.post("/api/account/delete", json={"password": "bad"}).status_code == 403
    assert user.post("/api/account/delete", json={"password": "correct-horse"}).status_code == 200
    with SessionLocal() as db:
        assert db.query(Memory).filter_by(user_id=uid).count() == 0
        assert db.query(Reminder).filter_by(user_id=uid).count() == 0


class FakeAI(BaseHTTPRequestHandler):
    """Stands in for a real provider so both wire formats can be checked."""
    seen: list = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        FakeAI.seen.append((self.path, dict(self.headers), body))
        args = {"title": "from the model", "priority": 1}
        if self.path.endswith("/v1/messages"):
            out = {"content": [{"type": "text", "text": "Sure."}, {"type": "tool_use", "name": "create_task", "input": args}]}
        else:
            out = {"choices": [{"message": {"content": "Sure.", "tool_calls": [
                {"function": {"name": "create_task", "arguments": json.dumps(args)}}]}}]}
        data = json.dumps(out).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


@pytest.fixture
def fake_ai():
    server = HTTPServer(("127.0.0.1", 0), FakeAI)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    FakeAI.seen = []
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


@pytest.mark.parametrize("provider,path", [("anthropic", "/v1/messages"), ("openai", "/chat/completions")])
def test_provider_adapters_consent_and_privacy(make_user, fake_ai, monkeypatch, provider, path):
    monkeypatch.setenv("AI_PROVIDER", provider)
    monkeypatch.setenv("AI_MODEL", "test-model")
    monkeypatch.setenv("AI_API_KEY", "test-key")
    monkeypatch.setenv("AI_BASE_URL", fake_ai)
    client = make_user()
    client.post("/api/memories", json={"content": "Likes green tea"})
    client.post("/api/memories", json={"content": "Takes medication for asthma"})
    m = say(client, "what should I drink?")
    assert FakeAI.seen == [] and m["meta"]["engine"] == "offline" and "allowed" in m["meta"]["warning"]
    client.patch("/api/settings", json={"ai_consent": True})
    m = say(client, "what tea should I drink?")
    assert m["meta"]["engine"] == provider and m["actions"][0]["status"] == "pending"
    sent_path, _, body = FakeAI.seen[-1]
    text = json.dumps(body)
    assert sent_path == path and "green tea" in text and "asthma" not in text and body["tools"]


def test_provider_failure_falls_back(make_user, monkeypatch):
    for key, value in {"AI_PROVIDER": "openai", "AI_MODEL": "m", "AI_BASE_URL": "http://127.0.0.1:1"}.items():
        monkeypatch.setenv(key, value)
    client = make_user(ai_consent=True)
    m = say(client, "what are my tasks")
    assert m["meta"]["engine"] == "offline" and "could not be reached" in m["meta"]["warning"]
    assert "no open tasks" in m["content"]
