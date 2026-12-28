from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from .. import models
from ..db import get_db
from ..limits import daily_limit, hit, usage_today
from ..models import Integration, User
from ..schemas import (
    AssistantPatch,
    DeleteAccountIn,
    MeOut,
    NotificationPrefsPatch,
    ProfilePatch,
    TodayOut,
)
from ..security import REFRESH_COOKIE, audit, current_user, verify_password
from ..services import google
from ..services.briefing import today

router = APIRouter(prefix="/api/me", tags=["Profile and settings"])


@router.get("", response_model=MeOut)
def me(user: User = Depends(current_user)):
    return MeOut.model_validate(user, from_attributes=True)


def _apply(db: Session, user: User, target, changes: dict):
    for key, value in changes.items():
        setattr(target, key, value)
    db.commit()
    return MeOut.model_validate(user, from_attributes=True)


@router.patch("/profile", response_model=MeOut)
def profile(data: ProfilePatch, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _apply(db, user, user.profile, data.changes())


@router.patch("/assistant", response_model=MeOut)
def assistant(
    data: AssistantPatch, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    return _apply(db, user, user.assistant, data.changes())


@router.patch("/notifications", response_model=MeOut)
def notifications(
    data: NotificationPrefsPatch, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    return _apply(db, user, user.notifications, data.changes())


@router.get("/today", response_model=TodayOut)
def my_day(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return TodayOut.model_validate(today(db, user), from_attributes=True)


@router.get("/usage")
def usage(user: User = Depends(current_user), db: Session = Depends(get_db)):
    own = db.query(Integration.id).filter_by(user_id=user.id, service="llm").first()
    return {
        "messages_today": usage_today(db, user.id).messages,
        "daily_limit": None if own else daily_limit(db, user),
    }


EXPORTED = [
    models.Conversation,
    models.Message,
    models.Memory,
    models.Task,
    models.Reminder,
    models.Notification,
    models.ToolExecution,
]


@router.get("/export")
def export(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Everything the user has written or saved, as JSON. Secrets are left out."""
    hit(f"export:{user.id}", 5, 3600)
    out = {"account": MeOut.model_validate(user, from_attributes=True).model_dump(mode="json")}
    for model in EXPORTED:
        rows = db.query(model).filter(model.user_id == user.id).all()
        out[model.__tablename__] = [
            {c.name: getattr(r, c.name) for c in model.__table__.columns if c.name != "user_id"}
            for r in rows
        ]
    documents = db.query(models.Document).filter_by(user_id=user.id)
    out["documents"] = [
        {"id": d.id, "filename": d.filename, "created_at": d.created_at} for d in documents
    ]
    return out


@router.post("/delete", status_code=204)
def delete_account(
    data: DeleteAccountIn,
    response: Response,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    hit(f"password:{user.id}", 10, 900)
    if not verify_password(data.password, user.password_hash):
        raise HTTPException(400, "The password is incorrect.")
    admins = db.query(User).filter_by(role="admin", is_active=True).count()
    if user.role == "admin" and admins == 1:
        raise HTTPException(400, "The only administrator account cannot be deleted.")
    for row in db.query(Integration).filter(
        Integration.user_id == user.id, Integration.service != "llm"
    ):
        google.disconnect(db, row)
    # Foreign keys cascade, so every record the user owns goes with the account.
    db.delete(user)
    audit(db, None, "account.deleted")
    db.commit()
    response.delete_cookie(REFRESH_COOKIE, path="/api/auth")
