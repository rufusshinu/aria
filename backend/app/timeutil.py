"""Timezone helpers and a small natural-language date/time parser."""
import re
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]


def zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except Exception:
        return ZoneInfo("UTC")


def local_now(tz: str) -> datetime:
    return datetime.now(zone(tz)).replace(tzinfo=None, microsecond=0)


def to_utc(local: datetime, tz: str) -> datetime:
    return local.replace(tzinfo=zone(tz)).astimezone(timezone.utc).replace(tzinfo=None)


def to_local(utc: datetime, tz: str) -> datetime:
    return utc.replace(tzinfo=timezone.utc).astimezone(zone(tz)).replace(tzinfo=None)


def clock(hour: int, minute: int, meridiem: str | None) -> time | None:
    if meridiem:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if meridiem.lower().startswith("p") else 0)
    return time(hour, minute) if 0 <= hour < 24 and 0 <= minute < 60 else None


def parse_when(text: str, now: datetime) -> tuple[date | None, time | None, str]:
    """Return (date, time, text with the date/time phrases removed)."""
    day = at = None
    rest = text

    def take(pattern: str):
        nonlocal rest
        m = re.search(pattern, rest, re.I)
        if m:
            rest = rest[: m.start()] + " " + rest[m.end():]
        return m

    if m := take(r"\bin (\d{1,4}) ?(minute|min|hour|hr|day|week)s?\b"):
        n, unit = int(m[1]), m[2].lower()
        if unit in ("day", "week"):
            day = now.date() + timedelta(days=n * (7 if unit == "week" else 1))
        else:
            target = now + timedelta(minutes=n * (60 if unit in ("hour", "hr") else 1))
            day, at = target.date(), target.time().replace(second=0)
    if m := take(r"\b(\d{4}-\d{2}-\d{2})\b"):
        try:
            day = date.fromisoformat(m[1])
        except ValueError:
            pass
    if m := take(r"\b(?:on )?(\d{1,2})(?:st|nd|rd|th)? (jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b"):
        try:
            day = date(now.year, MONTHS.index(m[2].lower()) + 1, int(m[1]))
            if day < now.date():
                day = day.replace(year=now.year + 1)
        except ValueError:
            pass
    if take(r"\bday after tomorrow\b"):
        day = now.date() + timedelta(days=2)
    elif take(r"\btomorrow\b"):
        day = now.date() + timedelta(days=1)
    elif take(r"\btoday\b"):
        day = now.date()
    elif take(r"\btonight\b"):
        day, at = now.date(), at or time(20, 0)
    elif m := take(r"\b(?:on |next |this )?(" + "|".join(WEEKDAYS) + r")\b"):
        ahead = (WEEKDAYS.index(m[1].lower()) - now.weekday()) % 7 or 7
        day = now.date() + timedelta(days=ahead)
    m = take(r"\b(?:at |by )?(\d{1,2})(?::(\d{2}))? ?(a\.?m\.?|p\.?m\.?)(?![a-z])") or take(r"\b(?:at|by) (\d{1,2})(?::(\d{2}))?()\b") or take(r"\b(\d{1,2}):(\d{2})()\b")
    if m:
        parsed = clock(int(m[1]), int(m[2] or 0), m[3] or None)
        if parsed:
            at = parsed
    if at and not day:
        day = now.date() if datetime.combine(now.date(), at) > now else now.date() + timedelta(days=1)
    return day, at, re.sub(r"\s+", " ", rest).strip(" ,.-")
