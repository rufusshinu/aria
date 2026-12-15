"""Automation engine: every assistant action goes through permission levels and the audit log.

Levels: 1 observe, 2 suggest, 3 prepare (needs approval), 4 execute reversible actions.
"""
import datetime as dt

from pydantic import Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import memory, planner, schemas
from .models import Action, Event, Goal, Memory, Record, Reminder, Task, User, utcnow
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
    action = Action(user_id=user.id, type=name, summary=describe(parsed), args=stored,
                    status="suggested" if level == 2 else "pending")
    db.add(action)
    if level >= 4:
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


UNDO_TABLES = {m.__tablename__: m for m in (Task, Reminder, Event, Goal, Record, Memory)}


def undo(db: Session, user: User, action: Action) -> None:
    if action.status != "executed":
        raise ValueError("Only executed actions can be undone")
    ref = action.ref or {}
    model = UNDO_TABLES.get(ref.get("table"))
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
