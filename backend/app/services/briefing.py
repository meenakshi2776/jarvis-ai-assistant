from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..db import utcnow
from ..models import Reminder, Task, User


def day_bounds(tz: ZoneInfo, now: datetime | None = None) -> tuple[datetime, datetime]:
    local = (now or utcnow()).astimezone(tz)
    start = datetime.combine(local.date(), time.min, tz)
    end = datetime.combine(local.date() + timedelta(days=1), time.min, tz)
    return start.astimezone(UTC), end.astimezone(UTC)


def today(db: Session, user: User, now: datetime | None = None) -> dict:
    tz = ZoneInfo(user.profile.timezone)
    start, end = day_bounds(tz, now)
    open_tasks = db.query(Task).filter(Task.user_id == user.id, Task.status != "done")
    tasks = (
        open_tasks.filter(or_(Task.due_at < end, Task.status == "in_progress"))
        .order_by(Task.due_at)
        .limit(50)
        .all()
    )
    reminders = (
        db.query(Reminder)
        .filter(
            Reminder.user_id == user.id,
            Reminder.status == "scheduled",
            Reminder.remind_at < end,
        )
        .order_by(Reminder.remind_at)
        .limit(50)
        .all()
    )
    overdue = [t for t in tasks if t.due_at and t.due_at < start]
    return {
        "tasks": [t for t in tasks if t not in overdue],
        "overdue": overdue,
        "reminders": reminders,
        "undated": open_tasks.filter(Task.due_at.is_(None), Task.status == "todo").count(),
    }


def clock(value: datetime, tz: ZoneInfo) -> str:
    return value.astimezone(tz).strftime("%I:%M %p").lstrip("0")


def briefing_text(db: Session, user: User, now: datetime | None = None) -> str:
    tz = ZoneInfo(user.profile.timezone)
    data = today(db, user, now)
    lines = []
    if data["overdue"]:
        lines.append("Overdue: " + "; ".join(t.title for t in data["overdue"][:5]))
    if data["tasks"]:
        lines.append(
            "Today: "
            + "; ".join(
                t.title + (f" ({clock(t.due_at, tz)})" if t.due_at else "")
                for t in data["tasks"][:8]
            )
        )
    if data["reminders"]:
        lines.append(
            "Reminders: "
            + "; ".join(f"{clock(r.remind_at, tz)} {r.text}" for r in data["reminders"][:8])
        )
    if not lines:
        lines.append("Nothing is due today.")
    if data["undated"]:
        lines.append(f"{data['undated']} open tasks have no due date.")
    return "\n".join(lines)
