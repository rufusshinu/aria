import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"
Repeat = Literal["none", "daily", "weekly"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class TaskIn(Strict):
    title: str = Field(min_length=1, max_length=200)
    priority: int = Field(2, ge=1, le=3, description="1 high, 2 medium, 3 low")
    due_date: dt.date | None = None
    minutes: int = Field(30, ge=5, le=600)
    goal_id: int | None = None
    done: bool = False


class GoalIn(Strict):
    title: str = Field(min_length=1, max_length=200)
    category: str = Field("personal", max_length=30)
    progress: int = Field(0, ge=0, le=100)
    target_date: dt.date | None = None


class EventIn(Strict):
    title: str = Field(min_length=1, max_length=200)
    date: dt.date
    start: str = Field(pattern=HHMM)
    end: str = Field(pattern=HHMM)
    repeat: Repeat = "none"
    kind: Literal["fixed", "plan"] = "fixed"
    task_id: int | None = None


class ReminderIn(Strict):
    text: str = Field(min_length=1, max_length=300)
    due_at: dt.datetime = Field(description="Local time of the user, ISO 8601 without offset")
    repeat: Repeat = "none"
    done: bool = False


class HabitIn(Strict):
    name: str = Field(min_length=1, max_length=100)


class RecordIn(Strict):
    kind: Literal["water", "sleep", "exercise", "food", "journal", "medication", "expense", "income", "saving"]
    date: dt.date | None = None
    value: float = Field(0, ge=0, le=1e10)
    category: str = Field("", max_length=40)
    note: str = Field("", max_length=4000)


class MemoryIn(Strict):
    content: str = Field(min_length=1, max_length=400)
    category: str = "other"
