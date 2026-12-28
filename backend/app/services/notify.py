"""Delivers due reminders, task alerts and morning briefings."""

import asyncio
import json
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
from pywebpush import WebPushException, webpush
from sqlalchemy import update
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import SessionLocal, utcnow
from ..models import (
    Notification,
    NotificationPreferences,
    PushSubscription,
    Reminder,
    Task,
    User,
)
from .briefing import briefing_text

log = logging.getLogger("jarvis.notify")
EXPO_PUSH = "https://exp.host/--/api/v2/push/send"


def push(db: Session, user_id: str, title: str, body: str) -> int:
    """Send to every registered device. Subscriptions that no longer exist are removed."""
    s = get_settings()
    sent = 0
    for sub in db.query(PushSubscription).filter_by(user_id=user_id).all():
        try:
            if sub.kind == "web" and s.push_enabled:
                webpush(
                    {"endpoint": sub.endpoint, "keys": sub.keys},
                    json.dumps({"title": title, "body": body}),
                    vapid_private_key=s.vapid_private_key,
                    vapid_claims={"sub": s.vapid_subject},
                    timeout=10,
                    ttl=3600,
                )
                sent += 1
            elif sub.kind == "expo":
                ticket = httpx.post(
                    EXPO_PUSH,
                    json={"to": sub.endpoint, "title": title, "body": body, "sound": "default"},
                    timeout=10,
                ).json()["data"]
                if ticket.get("status") == "ok":
                    sent += 1
                elif ticket.get("details", {}).get("error") == "DeviceNotRegistered":
                    db.delete(sub)
        except WebPushException as exc:
            if exc.response is not None and exc.response.status_code in (404, 410):
                db.delete(sub)
            else:
                log.warning("Web push failed")
        except (httpx.HTTPError, KeyError, ValueError, OSError):
            log.warning("Push delivery failed for one %s device", sub.kind)
    db.commit()
    return sent


def notify(db: Session, user_id: str, kind: str, title: str, body: str = "") -> None:
    db.add(Notification(user_id=user_id, kind=kind, title=title[:200], body=body))
    db.commit()
    push(db, user_id, title, body)


def next_occurrence(at: datetime, repeat: str, tz: ZoneInfo, now: datetime) -> datetime:
    """Advance in local time so that a 9:00 reminder stays at 9:00 across clock changes."""
    step = timedelta(days=1 if repeat == "daily" else 7)
    local = at.astimezone(tz).replace(tzinfo=None)
    while True:
        local += step
        candidate = local.replace(tzinfo=tz).astimezone(now.tzinfo)
        if candidate > now:
            return candidate


def tick(db: Session, now: datetime | None = None) -> dict:
    """One pass. Each item is claimed with a conditional update, so overlapping passes are safe."""
    now = now or utcnow()
    counts = {"reminders": 0, "tasks": 0, "briefings": 0}

    due = db.query(Reminder).filter(Reminder.status == "scheduled", Reminder.remind_at <= now)
    for reminder in due.order_by(Reminder.remind_at).limit(200).all():
        user = db.get(User, reminder.user_id)
        values = {"status": "delivered"}
        if reminder.repeat != "none":
            tz = ZoneInfo(user.profile.timezone)
            values = {"remind_at": next_occurrence(reminder.remind_at, reminder.repeat, tz, now)}
        claimed = db.execute(
            update(Reminder)
            .where(
                Reminder.id == reminder.id,
                Reminder.status == "scheduled",
                Reminder.remind_at == reminder.remind_at,
            )
            .values(**values)
        )
        db.commit()
        if claimed.rowcount and user.is_active:
            if user.notifications.reminders:
                notify(db, user.id, "reminder", reminder.text)
            counts["reminders"] += 1

    soon = db.query(Task).filter(
        Task.status != "done",
        Task.due_notified.is_(False),
        Task.due_at <= now + timedelta(minutes=30),
    )
    for task in soon.limit(200).all():
        claimed = db.execute(
            update(Task)
            .where(Task.id == task.id, Task.due_notified.is_(False))
            .values(due_notified=True)
        )
        db.commit()
        # Tasks that were already long overdue when first seen are not worth an alert.
        if claimed.rowcount and task.due_at > now - timedelta(hours=12):
            user = db.get(User, task.user_id)
            if user.is_active and user.notifications.tasks:
                notify(db, user.id, "task", f"Due soon: {task.title}")
                counts["tasks"] += 1

    for prefs in db.query(NotificationPreferences).filter_by(briefing=True).all():
        user = db.get(User, prefs.user_id)
        local = now.astimezone(ZoneInfo(user.profile.timezone))
        day = local.date().isoformat()
        if not user.is_active or prefs.last_briefing_on == day:
            continue
        hour, minute = map(int, prefs.briefing_time.split(":"))
        target = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if target <= local <= target + timedelta(hours=3):
            prefs.last_briefing_on = day
            db.commit()
            notify(db, user.id, "briefing", "Your day", briefing_text(db, user, now))
            counts["briefings"] += 1
    return counts


def run_tick() -> dict:
    with SessionLocal() as db:
        return tick(db)


async def scheduler(interval: float = 20) -> None:
    while True:
        try:
            await asyncio.to_thread(run_tick)
        except Exception:
            log.exception("Scheduler pass failed")
        await asyncio.sleep(interval)
