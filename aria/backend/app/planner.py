"""Deterministic day planner: fits open tasks into free time. Works without any AI provider."""
import re
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .memory import active
from .models import Event, Task, User
from .security import decrypt
from .timeutil import clock, local_now

BREAK = 10


def mins(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def hhmm(total: int) -> str:
    return f"{total // 60:02d}:{total % 60:02d}"


def working_hours(db: Session, user: User) -> tuple[int, int, bool]:
    """(start, end, learned): from memory if known, else 09:00-18:00."""
    for m in active(db, user):
        if m.key == "work_hours":
            found = re.findall(r"(\d{1,2})(?::(\d{2}))? ?(am|pm)?", decrypt(m.content), re.I)
            if len(found) >= 2:
                a, b = (clock(int(h), int(mm or 0), mer or None) for h, mm, mer in found[:2])
                if a and b:
                    start, end = a.hour * 60 + a.minute, b.hour * 60 + b.minute
                    if end <= start and end + 720 < 1440:
                        end += 720  # "9 to 5"
                    if end > start:
                        return start, end, True
    return 9 * 60, 18 * 60, False


def events_on(db: Session, user: User, day: date) -> list[Event]:
    rows = db.scalars(select(Event).where(Event.user_id == user.id, Event.date <= day))
    hits = [e for e in rows if e.date == day or e.repeat == "daily"
            or (e.repeat == "weekly" and e.date.weekday() == day.weekday())]
    return sorted(hits, key=lambda e: e.start)


def plan_day(db: Session, user: User, day: date) -> dict:
    start, end, learned = working_hours(db, user)
    now = local_now(user.timezone)
    if day == now.date():
        start = max(start, (now.hour * 60 + now.minute + 14) // 15 * 15)
    events = events_on(db, user, day)
    scheduled = {e.task_id for e in events if e.task_id}
    busy = sorted((mins(e.start), mins(e.end)) for e in events)
    free, cursor = [], start
    for a, b in busy:
        if a > cursor:
            free.append([cursor, min(a, end)])
        cursor = max(cursor, b)
    free.append([cursor, end])
    free = [s for s in free if s[1] - s[0] >= 15]

    tasks = db.scalars(select(Task).where(Task.user_id == user.id, Task.done.is_(False))).all()
    tasks = sorted((t for t in tasks if t.id not in scheduled),
                   key=lambda t: (not (t.due_date and t.due_date <= day), t.priority, t.due_date or date.max, t.id))
    blocks, unplaced = [], []
    for task in tasks:
        need = max(15, task.minutes)
        slot = next((s for s in free if s[1] - s[0] >= need), None)
        if not slot:
            unplaced.append(task.title)
            continue
        blocks.append({"task_id": task.id, "title": task.title, "start": hhmm(slot[0]), "end": hhmm(slot[0] + need)})
        slot[0] += need + BREAK
    blocks.sort(key=lambda b: b["start"])
    note = f"Used your working hours {hhmm(working_hours(db, user)[0])}–{hhmm(end)}." if learned else \
        "Assumed working hours of 09:00–18:00. Tell me yours and I'll use them."
    return {"date": day.isoformat(), "blocks": blocks, "unplaced": unplaced, "note": note,
            "fixed": [{"title": e.title, "start": e.start, "end": e.end} for e in events]}
