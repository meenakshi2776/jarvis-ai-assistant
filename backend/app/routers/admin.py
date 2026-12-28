"""Owner's dashboard. Returns counts and account status, never message text, memories or secrets."""

import hmac
from datetime import timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException
from sqlalchemy import func, text
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import SessionLocal, get_db, utcnow
from ..limits import app_settings
from ..models import (
    AppSetting,
    AuditLog,
    AuthSession,
    Document,
    ErrorLog,
    NotificationPreferences,
    ToolExecution,
    UsageDay,
    User,
)
from ..schemas import AdminUserOut, AdminUserPatch, AppSettingsPatch
from ..security import admin_user, audit
from ..services.hub import hub
from ..services.notify import notify, run_tick

router = APIRouter(prefix="/api/admin", tags=["Administration"])
internal = APIRouter(prefix="/api/internal", include_in_schema=False)


@router.get("/stats")
def stats(_: User = Depends(admin_user), db: Session = Depends(get_db)):
    now = utcnow()
    since = (now - timedelta(days=29)).date()
    by_day = {
        day: (messages, users)
        for day, messages, users in db.query(
            UsageDay.day, func.sum(UsageDay.messages), func.count(UsageDay.user_id)
        )
        .filter(UsageDay.day >= since.isoformat())
        .group_by(UsageDay.day)
    }
    days = [(since + timedelta(days=i)).isoformat() for i in range(30)]
    totals = (
        db.query(func.sum(UsageDay.input_tokens), func.sum(UsageDay.output_tokens))
        .filter(UsageDay.day >= since.isoformat())
        .one()
    )
    tools = (
        db.query(ToolExecution.tool, ToolExecution.status, func.count())
        .filter(ToolExecution.created_at >= now - timedelta(days=30))
        .group_by(ToolExecution.tool, ToolExecution.status)
        .all()
    )
    return {
        "users": db.query(User).count(),
        "active_7d": db.query(User).filter(User.last_seen_at >= now - timedelta(days=7)).count(),
        "new_7d": db.query(User).filter(User.created_at >= now - timedelta(days=7)).count(),
        "documents": db.query(Document).count(),
        "storage_bytes": db.query(func.sum(Document.size_bytes)).scalar() or 0,
        "input_tokens_30d": totals[0] or 0,
        "output_tokens_30d": totals[1] or 0,
        "days": [
            {"day": d, "messages": by_day.get(d, (0, 0))[0], "users": by_day.get(d, (0, 0))[1]}
            for d in days
        ],
        "tools": [{"tool": t, "status": s, "count": c} for t, s, c in tools],
    }


@router.get("/health")
def health(_: User = Depends(admin_user), db: Session = Depends(get_db)):
    s = get_settings()
    db.execute(text("SELECT 1"))
    return {
        "database": {"ok": True, "detail": db.get_bind().dialect.name},
        "language_model": {"ok": bool(s.llm_provider), "detail": s.llm_model or "users' own keys only"},
        "speech_recognition": {"ok": bool(s.stt_provider), "detail": s.stt_provider or "not set up"},
        "web_search": {"ok": bool(s.tavily_api_key), "detail": "Tavily" if s.tavily_api_key else "not set up"},
        "google": {"ok": s.google_enabled, "detail": "configured" if s.google_enabled else "not set up"},
        "email": {"ok": s.email_enabled, "detail": s.email_provider or "not set up"},
        "browser_push": {"ok": s.push_enabled, "detail": "configured" if s.push_enabled else "not set up"},
        "live_connections": {"ok": True, "detail": str(hub.count)},
    }  # fmt: skip


@router.get("/users", response_model=list[AdminUserOut])
def users(
    q: str = "", offset: int = 0, _: User = Depends(admin_user), db: Session = Depends(get_db)
):
    since = (utcnow() - timedelta(days=30)).date().isoformat()
    rows = db.query(User).order_by(User.created_at.desc())
    if q.strip():
        rows = rows.filter(User.email.contains(q.strip().lower(), autoescape=True))
    rows = rows.offset(max(offset, 0)).limit(100).all()
    sent = dict(
        db.query(UsageDay.user_id, func.sum(UsageDay.messages))
        .filter(UsageDay.day >= since, UsageDay.user_id.in_([u.id for u in rows]))
        .group_by(UsageDay.user_id)
        .all()
    )
    return [_user_out(u, sent.get(u.id, 0)) for u in rows]


def _user_out(u: User, messages: int = 0) -> AdminUserOut:
    return AdminUserOut(
        id=u.id,
        email=u.email,
        display_name=u.profile.display_name,
        role=u.role,
        is_active=u.is_active,
        email_verified=u.email_verified,
        daily_message_limit=u.daily_message_limit,
        created_at=u.created_at,
        last_seen_at=u.last_seen_at,
        messages_30d=messages,
    )


@router.patch("/users/{user_id}", response_model=AdminUserOut)
def edit_user(
    user_id: str,
    data: AdminUserPatch,
    admin: User = Depends(admin_user),
    db: Session = Depends(get_db),
):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(404, "Not found.")
    changes = data.changes()
    if user.id == admin.id and {"is_active", "role"} & changes.keys():
        raise HTTPException(400, "You cannot disable or demote your own account.")
    for key, value in changes.items():
        setattr(user, key, value)
    if not user.is_active:
        for session in db.query(AuthSession).filter_by(user_id=user.id).all():
            db.delete(session)
    audit(db, admin.id, "admin.user_changed", f"{user.id}: {', '.join(sorted(changes))}")
    db.commit()
    return _user_out(user)


@router.get("/settings")
def read_settings(_: User = Depends(admin_user), db: Session = Depends(get_db)):
    return {**app_settings(db), "default_daily_limit": get_settings().daily_message_limit}


def _announce(message: str) -> None:
    with SessionLocal() as db:
        wants = db.query(NotificationPreferences.user_id).filter_by(updates=True)
        for (user_id,) in wants.all():
            notify(db, user_id, "update", "Announcement", message)


@router.patch("/settings")
def write_settings(
    data: AppSettingsPatch,
    tasks: BackgroundTasks,
    admin: User = Depends(admin_user),
    db: Session = Depends(get_db),
):
    changes = data.changes()
    previous = app_settings(db)["announcement"]
    for key, value in changes.items():
        db.merge(AppSetting(key=key, value=value))
    audit(db, admin.id, "admin.settings_changed", ", ".join(sorted(changes)))
    db.commit()
    if changes.get("announcement") and changes["announcement"] != previous:
        tasks.add_task(_announce, changes["announcement"])
    return read_settings(admin, db)


@router.get("/errors")
def errors(_: User = Depends(admin_user), db: Session = Depends(get_db)):
    rows = db.query(ErrorLog).order_by(ErrorLog.created_at.desc()).limit(100)
    return [
        {
            "id": r.id,
            "request_id": r.request_id,
            "source": r.source,
            "kind": r.kind,
            "location": r.location,
            "created_at": r.created_at,
        }
        for r in rows
    ]


@router.get("/audit")
def audit_log(_: User = Depends(admin_user), db: Session = Depends(get_db)):
    rows = (
        db.query(AuditLog, User.email)
        .outerjoin(User, User.id == AuditLog.user_id)
        .order_by(AuditLog.created_at.desc())
        .limit(200)
    )
    return [
        {
            "id": r.id,
            "email": email,
            "action": r.action,
            "detail": r.detail,
            "created_at": r.created_at,
        }
        for r, email in rows
    ]


@internal.post("/tick")
def external_tick(x_tick_secret: str = Header(default="")):
    """For an outside scheduler. Keeps reminders on time on hosts that sleep when idle."""
    secret = get_settings().tick_secret
    if not secret or not hmac.compare_digest(secret.encode(), x_tick_secret.encode()):
        raise HTTPException(404, "Not found.")
    return run_tick()
