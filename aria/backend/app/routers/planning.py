"""CRUD for tasks, goals, events, reminders, habits and records, plus dashboard, progress and export."""
import io
from collections import defaultdict
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import actions, memory, planner, schemas
from ..db import get_db
from ..deps import current_user
from ..models import (Action, Conversation, Event, Goal, Habit, HabitLog, Message, Record, Reminder, Task, User, utcnow)
from ..security import decrypt, encrypt
from ..timeutil import local_now, to_local, to_utc

router = APIRouter(prefix="/api", tags=["planning"])


def serialise(item, user: User) -> dict:
    out = {}
    for column in item.__table__.columns:
        if column.name == "user_id":
            continue
        value = getattr(item, column.name)
        if isinstance(item, Reminder) and column.name == "due_at":
            value = to_local(value, user.timezone)
        if isinstance(item, Record) and column.name == "note":
            value = decrypt(value)
        if isinstance(value, datetime):
            value = value.isoformat() + ("Z" if column.name in ("created_at", "completed_at") else "")
        elif isinstance(value, date):
            value = value.isoformat()
        out[column.name] = value
    return out


def mine(db, user, model, *order):
    return db.scalars(select(model).where(model.user_id == user.id).order_by(*(order or (model.id,)))).all()


def find(db, user, model, item_id):
    try:
        return actions.owned(db, user, model, item_id)
    except LookupError:
        raise HTTPException(404, "Not found")


def crud(path: str, model, schema, create):
    def list_items(user: User = Depends(current_user), db: Session = Depends(get_db)):
        return [serialise(i, user) for i in mine(db, user, model)]

    def create_item(body: schema, user: User = Depends(current_user), db: Session = Depends(get_db)):
        try:
            ref = create(db, user, body)
        except (ValueError, LookupError) as exc:
            raise HTTPException(422, str(exc))
        db.commit()
        return serialise(db.get(model, ref["ids"][0]), user)

    def update_item(item_id: int, body: dict, user: User = Depends(current_user), db: Session = Depends(get_db)):
        item = find(db, user, model, item_id)
        current = {k: v for k, v in serialise(item, user).items() if k in schema.model_fields}
        unknown = set(body) - set(schema.model_fields)
        try:
            if unknown:
                raise ValueError(f"Unknown fields: {', '.join(unknown)}")
            parsed = schema.model_validate({**current, **body})
            if model is Event and parsed.end <= parsed.start:
                raise ValueError("End time must be after start time")
            if model is Task and parsed.goal_id:
                actions.owned(db, user, Goal, parsed.goal_id)
            if model is Event and parsed.task_id:
                actions.owned(db, user, Task, parsed.task_id)
        except (ValueError, LookupError) as exc:  # pydantic errors are ValueErrors
            raise HTTPException(422, str(exc).split("\n")[0])
        was_done = getattr(item, "done", None)
        for key in body:
            value = getattr(parsed, key)
            if model is Reminder and key == "due_at":
                value = to_utc(value.replace(tzinfo=None), user.timezone)
            if model is Record and key == "note":
                value = encrypt(value)
            setattr(item, key, value)
        if model is Task and was_done != item.done:
            item.completed_at = utcnow() if item.done else None
        db.commit()
        return serialise(item, user)

    def delete_item(item_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
        db.delete(find(db, user, model, item_id))
        db.commit()

    router.add_api_route(f"/{path}", list_items, methods=["GET"], name=f"list_{path}")
    router.add_api_route(f"/{path}", create_item, methods=["POST"], status_code=201, name=f"create_{path}")
    router.add_api_route(f"/{path}/{{item_id}}", update_item, methods=["PATCH"], name=f"update_{path}")
    router.add_api_route(f"/{path}/{{item_id}}", delete_item, methods=["DELETE"], status_code=204, name=f"delete_{path}")


def _create_habit(db, user, body):
    item = Habit(user_id=user.id, name=body.name)
    db.add(item)
    db.flush()
    return {"ids": [item.id]}


# ---- specific routes first so they win over /{item_id} ------------------

@router.get("/reminders/due")
def due_reminders(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Reminder).where(Reminder.user_id == user.id, Reminder.done.is_(False),
                                             Reminder.due_at <= utcnow()).order_by(Reminder.due_at))
    return [serialise(r, user) for r in rows]


@router.post("/reminders/{item_id}/dismiss")
def dismiss(item_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = find(db, user, Reminder, item_id)
    if r.repeat == "none":
        r.done = True
    else:
        step = timedelta(days=1 if r.repeat == "daily" else 7)
        local = to_local(r.due_at, user.timezone)
        while to_utc(local, user.timezone) <= utcnow():
            local += step
        r.due_at = to_utc(local, user.timezone)
    db.commit()
    return serialise(r, user)


@router.post("/reminders/{item_id}/snooze")
def snooze(item_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = find(db, user, Reminder, item_id)
    r.due_at, r.done = utcnow() + timedelta(minutes=10), False
    db.commit()
    return serialise(r, user)


@router.get("/schedule")
def schedule(day: date | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    day = day or local_now(user.timezone).date()
    return {"date": day.isoformat(), "events": [serialise(e, user) for e in planner.events_on(db, user, day)]}


@router.post("/schedule/plan")
def plan(day: date | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Preview only. Saving goes through /schedule/apply after the user approves."""
    return planner.plan_day(db, user, day or local_now(user.timezone).date())


@router.post("/schedule/auto")
def auto_plan(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """ARIA's daily job: prepare today's timetable once a day, following the user's permission level."""
    today = local_now(user.timezone).date()
    if not user.settings.get("auto_plan", True) or user.settings.get("level", 3) < 3:
        return {"action": None}
    if any(e.kind == "plan" for e in planner.events_on(db, user, today)):
        return {"action": None}
    recent = db.scalars(select(Action).where(Action.user_id == user.id, Action.type == "apply_plan")
                        .order_by(Action.id.desc()).limit(40)).all()
    todays = [a for a in recent if (a.args or {}).get("date") == today.isoformat() and a.status != "failed"]
    if todays:  # already proposed today: show it while it waits, never nag after a dismissal
        waiting = next((a for a in todays if a.status == "pending"), None)
        return {"action": actions.public(waiting) if waiting else None}
    try:
        action, _ = actions.propose(db, user, "plan_day", {"date": today.isoformat()})
    except ValueError:
        return {"action": None}
    db.commit()
    return {"action": actions.public(action) if action else None}


@router.post("/schedule/apply", status_code=201)
def apply(body: actions.ApplyPlan, user: User = Depends(current_user), db: Session = Depends(get_db)):
    try:
        ref = actions.apply_plan(db, user, body)
    except (ValueError, LookupError, KeyError) as exc:
        raise HTTPException(422, str(exc).split("\n")[0])
    db.add(Action(user_id=user.id, type="apply_plan", summary=f"Added {len(ref['ids'])} planned block(s) for {body.date}",
                  status="executed", ref=ref))
    db.commit()
    return ref


@router.post("/habits/{item_id}/toggle")
def toggle_habit(item_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    habit = find(db, user, Habit, item_id)
    today = local_now(user.timezone).date()
    log = db.scalar(select(HabitLog).where(HabitLog.habit_id == habit.id, HabitLog.date == today))
    if log:
        db.delete(log)
    else:
        db.add(HabitLog(user_id=user.id, habit_id=habit.id, date=today))
    db.commit()
    return {"done_today": log is None}


def habit_stats(db, user, today: date) -> list[dict]:
    logs = defaultdict(set)
    for log in mine(db, user, HabitLog):
        logs[log.habit_id].add(log.date)
    out = []
    for h in mine(db, user, Habit):
        days = logs[h.id]
        streak, d = 0, today if today in days else today - timedelta(days=1)
        while d in days:
            streak, d = streak + 1, d - timedelta(days=1)
        last7 = [(today - timedelta(days=i)) in days for i in range(6, -1, -1)]
        out.append({"id": h.id, "name": h.name, "done_today": today in days, "streak": streak, "last7": last7})
    return out


def progress_data(db, user) -> dict:
    now = local_now(user.timezone)
    today = now.date()
    week = [today - timedelta(days=i) for i in range(6, -1, -1)]
    tasks = mine(db, user, Task)
    completed = defaultdict(int)
    for t in tasks:
        if t.done and t.completed_at:
            completed[to_local(t.completed_at, user.timezone).date()] += 1
    goals = []
    for g in mine(db, user, Goal):
        linked = [t for t in tasks if t.goal_id == g.id]
        pct = round(100 * sum(t.done for t in linked) / len(linked)) if linked else g.progress
        goals.append({"id": g.id, "title": g.title, "category": g.category, "progress": pct,
                      "linked": len(linked), "target_date": g.target_date and g.target_date.isoformat()})
    records = mine(db, user, Record)
    series = {kind: [sum(r.value for r in records if r.kind == kind and r.date == d) for d in week]
              for kind in ("water", "sleep", "exercise")}
    month = [r for r in records if (r.date.year, r.date.month) == (today.year, today.month)]
    spend = defaultdict(float)
    for r in month:
        if r.kind == "expense":
            spend[r.category or "other"] += r.value
    habits = habit_stats(db, user, today)
    overdue = [t for t in tasks if not t.done and t.due_date and t.due_date < today]
    done_week = sum(completed[d] for d in week)
    tips = []
    if overdue:
        tips.append(f"{len(overdue)} task(s) are past their due date. You could reschedule or break down the biggest one.")
    slept = [v for v in series["sleep"] if v]
    if len(slept) >= 3 and sum(slept) / len(slept) < 7:
        tips.append(f"You logged an average of {sum(slept)/len(slept):.1f} h sleep over {len(slept)} nights. Worth a look if you feel tired.")
    budget = user.settings.get("budget") or 0
    if budget and sum(spend.values()) > 0.8 * budget:
        tips.append(f"This month's logged spending is {round(100*sum(spend.values())/budget)}% of your budget.")
    if not tips and done_week:
        tips.append(f"You completed {done_week} task(s) in the last 7 days.")
    total = len(tasks)
    return {"days": [d.isoformat() for d in week], "completed": [completed[d] for d in week],
            "done_week": done_week, "done_total": sum(t.done for t in tasks), "total": total, "open": sum(not t.done for t in tasks), "overdue": len(overdue),
            "completion_rate": round(100 * sum(t.done for t in tasks) / total) if total else None,
            "goals": goals, "habits": habits, "series": series,
            "spending": dict(spend), "spent": sum(spend.values()), "budget": budget,
            "saved": sum(r.value for r in records if r.kind == "saving"), "suggestions": tips}


@router.get("/progress")
def progress(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return progress_data(db, user)


@router.get("/dashboard")
def dashboard(user: User = Depends(current_user), db: Session = Depends(get_db)):
    today = local_now(user.timezone).date()
    open_ = [t for t in mine(db, user, Task) if not t.done]
    open_.sort(key=lambda t: (t.due_date or date.max, t.priority, t.id))
    reminders = db.scalars(select(Reminder).where(Reminder.user_id == user.id, Reminder.done.is_(False))
                           .order_by(Reminder.due_at).limit(5))
    return {"date": today.isoformat(), "tasks": [serialise(t, user) for t in open_[:6]],
            "events": [serialise(e, user) for e in planner.events_on(db, user, today)],
            "reminders": [serialise(r, user) for r in reminders], "progress": progress_data(db, user),
            "due_today": sum(1 for t in open_ if t.due_date and t.due_date <= today)}


@router.get("/reports/weekly.pdf")
def weekly_pdf(user: User = Depends(current_user), db: Session = Depends(get_db)):
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
    from xml.sax.saxutils import escape

    p, styles = progress_data(db, user), getSampleStyleSheet()
    flow = [Paragraph(f"ARIA weekly report: {escape(user.name)}", styles["Title"]),
            Paragraph(f"{p['days'][0]} to {p['days'][-1]}", styles["Normal"]), Spacer(1, 12)]

    def section(title, lines):
        flow.append(Paragraph(title, styles["Heading2"]))
        flow.extend(Paragraph(escape(line), styles["Normal"]) for line in (lines or ["Nothing recorded."]))

    section("Tasks", [f"Completed in 7 days: {p['done_week']}", f"Open: {p['open']}", f"Overdue: {p['overdue']}"])
    section("Goals", [f"{g['title']}: {g['progress']}%" for g in p["goals"]])
    section("Habits", [f"{h['name']}: {sum(h['last7'])}/7 days, streak {h['streak']}" for h in p["habits"]])
    section("Spending this month", [f"{k}: {v:,.2f}" for k, v in p["spending"].items()])
    section("Suggestions", p["suggestions"])
    buffer = io.BytesIO()
    SimpleDocTemplate(buffer).build(flow)
    return Response(buffer.getvalue(), media_type="application/pdf",
                    headers={"Content-Disposition": 'attachment; filename="aria-weekly-report.pdf"'})


@router.get("/export")
def export(user: User = Depends(current_user), db: Session = Depends(get_db)):
    data = {"account": {"name": user.name, "email": user.email, "timezone": user.timezone, "settings": user.settings},
            "memories": [memory.serialise(m) for m in mine(db, user, memory.Memory)]}
    for model in (Conversation, Message, Goal, Task, Event, Reminder, Habit, HabitLog, Record):
        data[model.__tablename__] = [serialise(i, user) for i in mine(db, user, model)]
    data["actions"] = [actions.public(a) for a in mine(db, user, Action)]
    actions.audit(db, user, "security", "Exported personal data")
    db.commit()
    return data


crud("tasks", Task, schemas.TaskIn, actions.create_task)
crud("goals", Goal, schemas.GoalIn, actions.create_goal)
crud("events", Event, schemas.EventIn, actions.create_event)
crud("reminders", Reminder, schemas.ReminderIn, actions.create_reminder)
crud("habits", Habit, schemas.HabitIn, _create_habit)
crud("records", Record, schemas.RecordIn, actions.log_record)
