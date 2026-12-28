"""Rate limits and daily usage.

Request limits live in process memory, which is correct for the single instance this project
deploys. Running several instances would need a shared store such as Redis.
"""

import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .config import get_settings
from .db import utcnow
from .models import AppSetting, UsageDay, User
from .security import client_ip

_hits: dict[str, deque] = defaultdict(deque)

DEFAULT_APP_SETTINGS = {
    "registration_open": True,
    "daily_message_limit": None,  # None falls back to DAILY_MESSAGE_LIMIT
    "announcement": "",
}


def hit(key: str, limit: int, seconds: int) -> None:
    now = time.monotonic()
    window = _hits[key]
    while window and window[0] <= now - seconds:
        window.popleft()
    if len(window) >= limit:
        raise HTTPException(
            429,
            "Too many requests. Wait a moment and try again.",
            headers={"Retry-After": str(int(window[0] + seconds - now) + 1)},
        )
    window.append(now)
    if len(_hits) > 20000:
        for k in [k for k, w in _hits.items() if not w or w[-1] < now - 3600]:
            del _hits[k]


def reset() -> None:
    _hits.clear()


def per_ip(name: str, limit: int, seconds: int):
    def check(request: Request):
        hit(f"{name}:{client_ip(request)}", limit, seconds)

    return check


def app_settings(db: Session) -> dict:
    stored = {row.key: row.value for row in db.query(AppSetting)}
    return {**DEFAULT_APP_SETTINGS, **stored}


def daily_limit(db: Session, user: User) -> int:
    if user.daily_message_limit is not None:
        return user.daily_message_limit
    configured = app_settings(db)["daily_message_limit"]
    return get_settings().daily_message_limit if configured is None else configured


def usage_today(db: Session, user_id: str) -> UsageDay:
    day = utcnow().date().isoformat()
    row = db.query(UsageDay).filter_by(user_id=user_id, day=day).first()
    if row:
        return row
    try:
        row = UsageDay(user_id=user_id, day=day)
        db.add(row)
        db.commit()
    except IntegrityError:
        db.rollback()
        row = db.query(UsageDay).filter_by(user_id=user_id, day=day).one()
    return row


def add_usage(db: Session, user_id: str, **amounts: int) -> None:
    row = usage_today(db, user_id)
    values = {k: getattr(UsageDay, k) + v for k, v in amounts.items()}
    db.execute(update(UsageDay).where(UsageDay.id == row.id).values(**values))
    db.commit()


def take_message(db: Session, user: User) -> None:
    """Count one message, or refuse it. The check and the increment are one statement."""
    row = usage_today(db, user.id)
    limit = daily_limit(db, user)
    result = db.execute(
        update(UsageDay)
        .where(UsageDay.id == row.id, UsageDay.messages < limit)
        .values(messages=UsageDay.messages + 1)
    )
    db.commit()
    if result.rowcount == 0:
        raise HTTPException(
            429, f"You have used all {limit} messages for today. The limit resets at midnight UTC."
        )
