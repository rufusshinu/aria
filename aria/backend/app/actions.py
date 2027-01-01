"""Automation engine: every assistant action goes through permission levels and the audit log.

Levels: 1 observe, 2 suggest, 3 prepare (needs approval), 4 execute reversible actions.
"""
import datetime as dt

from typing import Literal

from pydantic import Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import memory, planner, schemas
from .models import Action, Event, Goal, Habit, HabitLog, Memory, Record, Reminder, Task, User, utcnow
from .security import encrypt
from .timeutil import local_now, to_utc


class CompleteTask(schemas.Strict):
    task_id: int


class Remember(schemas.MemoryIn):
    pass


class PlanDay(schemas.Strict):
    date: dt.date | None = None


class ApplyPlan(schemas.Strict):
    date: str
    blocks: list[dict] = Field(max_length=50)


class UpdateTask(schemas.Strict):
    task_id: int
    title: str | None = Field(None, min_length=1, max_length=200)
    priority: int | None = Field(None, ge=1, le=3)
    due_date: dt.date | None = None
    minutes: int | None = Field(None, ge=5, le=600)


class DeleteTask(schemas.Strict):
    task_id: int


class UpdateEvent(schemas.Strict):
    event_id: int
    title: str | None = Field(None, min_length=1, max_length=200)
    date: dt.date | None = None
    start: str | None = Field(None, pattern=schemas.HHMM)
    end: str | None = Field(None, pattern=schemas.HHMM)


class DeleteEvent(schemas.Strict):
    event_id: int


class UpdateGoal(schemas.Strict):
    goal_id: int
    title: str | None = Field(None, min_length=1, max_length=200)
    progress: int | None = Field(None, ge=0, le=100)


class CreateHabit(schemas.Strict):
    name: str = Field(min_length=1, max_length=100)


class CheckHabit(schemas.Strict):
    habit_id: int


# Settings ARIA may change. Permission level, AI consent and sensitive-memory consent are deliberately
# absent: only the user can widen what ARIA is allowed to do.
SETTING_TYPES = {"theme": Literal["dark", "light"], "speak_replies": bool, "language": str, "remember": bool,
                 "budget": float, "currency": str, "auto_plan": bool}


class UpdateSetting(schemas.Strict):
    key: Literal["theme", "speak_replies", "language", "remember", "budget", "currency", "auto_plan"]
    value: str | float | bool


class UpdateProfile(schemas.Strict):
    name: str | None = Field(None, min_length=1, max_length=80)
    timezone: str | None = Field(None, max_length=64)


DATE_FIELDS = {"due_date", "date", "target_date"}


def _snapshot(item, fields) -> dict:
    out = {}
    for f in fields:
        v = getattr(item, f)
        out[f] = v.isoformat() if isinstance(v, (dt.date, dt.datetime)) else v
    return out


def _coerce(values: dict) -> dict:
    return {k: (dt.date.fromisoformat(v) if k in DATE_FIELDS and isinstance(v, str) else v) for k, v in values.items()}


def owned(db: Session, user: User, model, item_id: int):
    item = db.get(model, item_id)
    if not item or item.user_id != user.id:
        raise LookupError(f"{model.__name__} not found")
    return item


def _add(db, user, item) -> dict:
    item.user_id = user.id
    db.add(item)
    db.flush()
    return {"table": item.__tablename__, "ids": [item.id]}


def create_task(db, user, a: schemas.TaskIn):
    if a.goal_id:
        owned(db, user, Goal, a.goal_id)
    return _add(db, user, Task(**a.model_dump()))


def create_reminder(db, user, a: schemas.ReminderIn):
    data = a.model_dump()
    data["due_at"] = to_utc(a.due_at.replace(tzinfo=None), user.timezone)
    return _add(db, user, Reminder(**data))


def create_event(db, user, a: schemas.EventIn):
    if a.end <= a.start:
        raise ValueError("End time must be after start time")
    if a.task_id:
        owned(db, user, Task, a.task_id)
    return _add(db, user, Event(**a.model_dump()))


def create_goal(db, user, a: schemas.GoalIn):
    return _add(db, user, Goal(**a.model_dump()))


def log_record(db, user, a: schemas.RecordIn):
    data = a.model_dump()
    data["date"] = a.date or local_now(user.timezone).date()
    data["note"] = encrypt(a.note)
    return _add(db, user, Record(**data))


def complete_task(db, user, a: CompleteTask):
    task = owned(db, user, Task, a.task_id)
    task.done, task.completed_at = True, utcnow()
    return {"table": "tasks", "completed": task.id}


def _update(db, user, model, item_id, changes: dict, fields: tuple) -> dict:
    item = owned(db, user, model, item_id)
    changes = {k: v for k, v in changes.items() if v is not None}
    if not changes:
        raise ValueError("Nothing to change")
    before = _snapshot(item, changes)
    for k, v in changes.items():
        setattr(item, k, v)
    return {"table": model.__tablename__, "restore": [{"id": item.id, "values": before}]}


def _delete(db, user, model, item_id, fields: tuple) -> dict:
    item = owned(db, user, model, item_id)
    row = {"id": item.id, "values": _snapshot(item, fields)}
    db.delete(item)
    return {"table": model.__tablename__, "recreate": [row]}


TASK_FIELDS = ("title", "priority", "due_date", "minutes", "done", "goal_id")
EVENT_FIELDS = ("title", "date", "start", "end", "repeat", "kind", "task_id")
GOAL_FIELDS = ("title", "category", "progress", "target_date")


def update_task(db, user, a: UpdateTask):
    return _update(db, user, Task, a.task_id, a.model_dump(exclude={"task_id"}), TASK_FIELDS)


def delete_task(db, user, a: DeleteTask):
    return _delete(db, user, Task, a.task_id, TASK_FIELDS)


def update_event(db, user, a: UpdateEvent):
    item = owned(db, user, Event, a.event_id)
    if (a.start or item.start) >= (a.end or item.end):
        raise ValueError("End time must be after start time")
    return _update(db, user, Event, a.event_id, a.model_dump(exclude={"event_id"}), EVENT_FIELDS)


def delete_event(db, user, a: DeleteEvent):
    return _delete(db, user, Event, a.event_id, EVENT_FIELDS)


def update_goal(db, user, a: UpdateGoal):
    return _update(db, user, Goal, a.goal_id, a.model_dump(exclude={"goal_id"}), GOAL_FIELDS)


def create_habit(db, user, a: CreateHabit):
    return _add(db, user, Habit(name=a.name))


def check_habit(db, user, a: CheckHabit):
    owned(db, user, Habit, a.habit_id)
    today = local_now(user.timezone).date()
    if db.scalar(select(HabitLog).where(HabitLog.habit_id == a.habit_id, HabitLog.date == today)):
        raise ValueError("That habit is already ticked off today")
    return _add(db, user, HabitLog(habit_id=a.habit_id, date=today))


def update_setting(db, user, a: UpdateSetting):
    value = a.value
    if a.key in ("speak_replies", "remember", "auto_plan"):
        if not isinstance(value, bool):
            raise ValueError("That setting is on or off")
    elif a.key == "theme":
        if value not in ("dark", "light"):
            raise ValueError("Theme must be dark or light")
    elif a.key == "budget":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1e10:
            raise ValueError("Budget must be a number")
        value = float(value)
    elif not isinstance(value, str) or not value or len(value) > (4 if a.key == "currency" else 12):
        raise ValueError(f"Invalid {a.key}")
    current = user.settings or {}
    ref = {"table": "users", "setting": {"key": a.key, "had": a.key in current, "old": current.get(a.key)}}
    user.settings = {**current, a.key: value}
    return ref


def update_profile(db, user, a: UpdateProfile):
    changes = {k: v for k, v in a.model_dump().items() if v is not None}
    if not changes:
        raise ValueError("Nothing to change")
    if "timezone" in changes:
        import zoneinfo
        try:
            zoneinfo.ZoneInfo(changes["timezone"])
        except Exception:
            raise ValueError("That isn't a valid time zone name, for example Asia/Kolkata")
    before = {k: getattr(user, k) for k in changes}
    for k, v in changes.items():
        setattr(user, k, v)
    return {"table": "users", "profile": before}


def remember_fact(db, user, a: Remember):
    if not user.settings.get("remember", True):
        raise ValueError("Memory is switched off in Settings")
    outcome, item = memory.remember(db, user, a.content, a.category, source="assistant")
    if not item:
        raise ValueError("Sensitive information needs your permission in Settings"
                         if outcome == "needs_permission" else "I won't store passwords, PINs or card numbers")
    return {"table": "memories", "ids": [item.id]} if outcome != "known" else {}


def apply_plan(db, user, a: ApplyPlan):
    ids = []
    existing = planner.events_on(db, user, dt.date.fromisoformat(a.date))
    for block in a.blocks:
        if any(e.task_id and e.task_id == block.get("task_id") or
               (block["start"] < e.end and e.start < block["end"]) for e in existing):
            continue  # already scheduled, or the slot has since been taken
        event = schemas.EventIn(title=block["title"], date=a.date, start=block["start"], end=block["end"],
                                kind="plan", task_id=block.get("task_id"))
        ids += create_event(db, user, event)["ids"]
    if not ids:
        raise ValueError("These blocks are already scheduled or the time is taken. Ask for a new plan.")
    return {"table": "events", "ids": ids}


def _changes(a, *skip) -> str:
    return ", ".join(f"{k} → {v}" for k, v in a.model_dump(exclude=set(skip)).items() if v is not None)


# Always wait for the user's approval, even at permission level 4.
CONFIRM_ALWAYS = {"delete_task", "delete_event", "update_setting", "update_profile"}
TITLED = {"task_id": Task, "event_id": Event, "goal_id": Goal, "habit_id": Habit}


# name -> (schema, handler, description, summary)
ACTIONS = {
    "create_task": (schemas.TaskIn, create_task, "Add a task to the user's task list.",
                    lambda a: f"Add task “{a.title}”" + (f" due {a.due_date}" if a.due_date else "")),
    "create_reminder": (schemas.ReminderIn, create_reminder, "Set a reminder at a local date and time.",
                        lambda a: f"Remind you to “{a.text}” on {a.due_at:%d %b at %H:%M}"),
    "create_event": (schemas.EventIn, create_event, "Add a timetable or calendar event.",
                     lambda a: f"Schedule “{a.title}” on {a.date} {a.start}–{a.end}"),
    "create_goal": (schemas.GoalIn, create_goal, "Add a goal to track.", lambda a: f"Add goal “{a.title}”"),
    "log_record": (schemas.RecordIn, log_record,
                   "Log water (glasses), sleep (hours), exercise (minutes), food, journal, expense or saving.",
                   lambda a: f"Log {a.kind}: {a.value:g}" + (f" ({a.category})" if a.category else "")),
    "complete_task": (CompleteTask, complete_task, "Mark a task done by its id.",
                      lambda a: f"Mark task #{a.task_id} as done"),
    "remember": (Remember, remember_fact, "Remember a lasting fact or preference the user stated.",
                 lambda a: f"Remember: {a.content}"),
    "update_task": (UpdateTask, update_task, "Change a task's title, priority (1 high to 3 low), due date or minutes, by id.",
                    lambda a: f"Update task #{a.task_id}: " + _changes(a, "task_id")),
    "delete_task": (DeleteTask, delete_task, "Delete a task by id.", lambda a: f"Delete task #{a.task_id}"),
    "update_event": (UpdateEvent, update_event, "Move or rename a timetable event by id.",
                     lambda a: f"Update event #{a.event_id}: " + _changes(a, "event_id")),
    "delete_event": (DeleteEvent, delete_event, "Remove a timetable event by id.", lambda a: f"Delete event #{a.event_id}"),
    "update_goal": (UpdateGoal, update_goal, "Change a goal's title or set its progress (0-100), by id.",
                    lambda a: f"Update goal #{a.goal_id}: " + _changes(a, "goal_id")),
    "create_habit": (CreateHabit, create_habit, "Start tracking a daily habit.", lambda a: f"Add habit “{a.name}”"),
    "check_habit": (CheckHabit, check_habit, "Tick a habit off for today, by id.", lambda a: f"Tick off habit #{a.habit_id} today"),
    "update_setting": (UpdateSetting, update_setting,
                       "Change one app setting: theme (dark/light), speak_replies, language, remember, budget (monthly number), "
                       "currency, auto_plan (plan my day automatically). Never permission level or consent.",
                       lambda a: f"Change setting {a.key} to {a.value}"),
    "update_profile": (UpdateProfile, update_profile, "Change the user's display name or time zone.",
                       lambda a: "Update profile: " + _changes(a)),
    "apply_plan": (ApplyPlan, apply_plan, "",
                   lambda a: f"Add {len(a.blocks)} planned block(s) to your timetable for {a.date}"),
}


def tool_specs() -> list[dict]:
    specs = [{"name": n, "description": d, "parameters": s.model_json_schema()}
             for n, (s, _, d, _) in ACTIONS.items() if d]
    specs.append({"name": "plan_day", "parameters": PlanDay.model_json_schema(),
                  "description": "Propose a timetable for a day from open tasks and fixed events."})
    return specs


def public(a: Action) -> dict:
    return {"id": a.id, "type": a.type, "summary": a.summary, "status": a.status,
            "created_at": a.created_at.isoformat() + "Z"}


def audit(db: Session, user: User, kind: str, summary: str) -> None:
    db.add(Action(user_id=user.id, type=kind, summary=summary, status="event"))


def propose(db: Session, user: User, name: str, args: dict) -> tuple[Action | None, dict | None]:
    """Validate an action and run, queue or merely suggest it according to the permission level."""
    level = user.settings.get("level", 3)
    plan = None
    if name == "plan_day":
        request = PlanDay.model_validate(args)
        plan = planner.plan_day(db, user, request.date or local_now(user.timezone).date())
        if not plan["blocks"]:
            return None, plan
        name, args = "apply_plan", {"date": plan["date"], "blocks": plan["blocks"]}
    if name not in ACTIONS:
        raise ValueError(f"Unknown action {name}")
    schema, _, _, describe = ACTIONS[name]
    parsed = schema.model_validate(args)
    if level <= 1:
        return None, plan
    stored = parsed.model_dump(mode="json")
    if name == "remember" and memory.SENSITIVE.search(parsed.content):
        stored["content"] = "[sensitive]"
        if not user.settings.get("allow_sensitive"):
            raise ValueError("Sensitive information needs your permission in Settings")
        level = 4  # permission already given; do not keep a plaintext copy in a pending action
        action = Action(user_id=user.id, type=name, summary="Remember a sensitive detail", args=stored, status="pending")
        db.add(action)
        _run(db, user, action, parsed)
        return action, plan
    if name == "log_record" and parsed.note:
        stored["note"] = encrypt(parsed.note)
    summary = describe(parsed)
    for field, model in TITLED.items():
        if getattr(parsed, field, None) is not None:
            item = owned(db, user, model, getattr(parsed, field))  # unknown or foreign ids are refused here
            summary = summary.replace(f"#{getattr(parsed, field)}", f"“{getattr(item, 'title', None) or item.name}”", 1)
    action = Action(user_id=user.id, type=name, summary=summary, args=stored,
                    status="suggested" if level == 2 else "pending")
    db.add(action)
    if level >= 4 and name not in CONFIRM_ALWAYS:
        _run(db, user, action, parsed)
    db.flush()
    return action, plan


def _run(db: Session, user: User, action: Action, parsed) -> None:
    try:
        action.ref = ACTIONS[action.type][1](db, user, parsed)
        action.status = "executed"
    except (ValueError, LookupError, KeyError, ValidationError) as exc:
        action.status = "failed"
        action.summary += f" — failed: {exc}"


def approve(db: Session, user: User, action: Action) -> None:
    if action.status != "pending":
        raise ValueError("This action is no longer waiting for approval")
    args = dict(action.args)
    if action.type == "log_record":
        from .security import decrypt
        args["note"] = decrypt(args.get("note", ""))
    _run(db, user, action, ACTIONS[action.type][0].model_validate(args))


UNDO_TABLES = {m.__tablename__: m for m in (Task, Reminder, Event, Goal, Record, Memory, Habit, HabitLog)}


def undo(db: Session, user: User, action: Action) -> None:
    if action.status != "executed":
        raise ValueError("Only executed actions can be undone")
    ref = action.ref or {}
    if "setting" in ref:
        s, current = ref["setting"], dict(user.settings or {})
        current.pop(s["key"], None)
        if s["had"]:
            current[s["key"]] = s["old"]
        user.settings = current
    if "profile" in ref:
        for k, v in ref["profile"].items():
            setattr(user, k, v)
    model = UNDO_TABLES.get(ref.get("table"))
    for row in ref.get("restore", []):
        item = db.get(model, row["id"])
        if item and item.user_id == user.id:
            for k, v in _coerce(row["values"]).items():
                setattr(item, k, v)
    for row in ref.get("recreate", []):
        if model and not db.get(model, row["id"]):
            db.add(model(id=row["id"], user_id=user.id, **_coerce(row["values"])))
    if model:
        if "completed" in ref:
            task = db.scalar(select(Task).where(Task.id == ref["completed"], Task.user_id == user.id))
            if task:
                task.done, task.completed_at = False, None
        for item_id in ref.get("ids", []):
            item = db.get(model, item_id)
            if item and item.user_id == user.id:
                db.delete(item)
    action.status = "undone"
