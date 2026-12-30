"""Tasks, reminders, memories, documents and notifications. Every query is scoped to the caller."""

from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Response, UploadFile
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db, utcnow
from ..limits import hit
from ..models import (
    Document,
    DocumentChunk,
    Memory,
    Notification,
    PushSubscription,
    Reminder,
    Task,
    User,
)
from ..schemas import (
    DocumentOut,
    MemoryIn,
    MemoryOut,
    NotificationOut,
    PushIn,
    PushRemoveIn,
    ReminderIn,
    ReminderOut,
    ReminderPatch,
    TaskIn,
    TaskOut,
    TaskPatch,
)
from ..security import current_user, owned
from ..services import attachments, documents
from ..tools.catalog import MAX_ROWS

router = APIRouter(prefix="/api")


def _save(db: Session, row):
    db.add(row)
    db.commit()
    return row


def _room(db: Session, model, user: User, limit: int = MAX_ROWS):
    if db.query(model).filter_by(user_id=user.id).count() >= limit:
        raise HTTPException(409, "The limit for saved items was reached. Delete some first.")


def _remove(db: Session, model, record_id: str, user: User):
    db.delete(owned(db, model, record_id, user))
    db.commit()


@router.get("/tasks", response_model=list[TaskOut], tags=["Tasks"])
def tasks(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.query(Task).filter_by(user_id=user.id)
    return rows.order_by(Task.due_at.is_(None), Task.due_at, Task.created_at).all()


@router.post("/tasks", response_model=TaskOut, status_code=201, tags=["Tasks"])
def add_task(data: TaskIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    _room(db, Task, user)
    return _save(db, Task(user_id=user.id, **data.model_dump()))


@router.patch("/tasks/{task_id}", response_model=TaskOut, tags=["Tasks"])
def edit_task(
    task_id: str,
    data: TaskPatch,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    row = owned(db, Task, task_id, user)
    changes = data.changes()
    for key, value in changes.items():
        setattr(row, key, value)
    if "status" in changes:
        row.completed_at = utcnow() if row.status == "done" else None
    if "due_at" in changes:
        row.due_notified = False
    return _save(db, row)


@router.delete("/tasks/{task_id}", status_code=204, tags=["Tasks"])
def delete_task(task_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    _remove(db, Task, task_id, user)


@router.get("/reminders", response_model=list[ReminderOut], tags=["Reminders"])
def reminders(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.query(Reminder).filter(Reminder.user_id == user.id, Reminder.status != "dismissed")
    return rows.order_by(Reminder.remind_at).all()


@router.post("/reminders", response_model=ReminderOut, status_code=201, tags=["Reminders"])
def add_reminder(
    data: ReminderIn, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    if data.remind_at <= utcnow():
        raise HTTPException(422, "Choose a time in the future.")
    _room(db, Reminder, user)
    return _save(db, Reminder(user_id=user.id, **data.model_dump()))


@router.patch("/reminders/{reminder_id}", response_model=ReminderOut, tags=["Reminders"])
def edit_reminder(
    reminder_id: str,
    data: ReminderPatch,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    row = owned(db, Reminder, reminder_id, user)
    changes = data.changes()
    if "remind_at" in changes:
        if changes["remind_at"] <= utcnow():
            raise HTTPException(422, "Choose a time in the future.")
        changes.setdefault("status", "scheduled")
    for key, value in changes.items():
        setattr(row, key, value)
    return _save(db, row)


@router.delete("/reminders/{reminder_id}", status_code=204, tags=["Reminders"])
def delete_reminder(
    reminder_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    _remove(db, Reminder, reminder_id, user)


@router.get("/memories", response_model=list[MemoryOut], tags=["Memory"])
def memories(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return db.query(Memory).filter_by(user_id=user.id).order_by(Memory.created_at.desc()).all()


@router.post("/memories", response_model=MemoryOut, status_code=201, tags=["Memory"])
def add_memory(data: MemoryIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    _room(db, Memory, user, 300)
    return _save(db, Memory(user_id=user.id, content=data.content))


@router.patch("/memories/{memory_id}", response_model=MemoryOut, tags=["Memory"])
def edit_memory(
    memory_id: str,
    data: MemoryIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    row = owned(db, Memory, memory_id, user)
    row.content = data.content
    return _save(db, row)


@router.delete("/memories/{memory_id}", status_code=204, tags=["Memory"])
def delete_memory(
    memory_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    _remove(db, Memory, memory_id, user)


@router.delete("/memories", status_code=204, tags=["Memory"])
def clear_memories(user: User = Depends(current_user), db: Session = Depends(get_db)):
    for row in db.query(Memory).filter_by(user_id=user.id):
        db.delete(row)
    db.commit()


@router.get("/documents", response_model=list[DocumentOut], tags=["Documents"])
def list_documents(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return db.query(Document).filter_by(user_id=user.id).order_by(Document.created_at.desc()).all()


@router.post("/documents", response_model=DocumentOut, status_code=201, tags=["Documents"])
def upload(file: UploadFile, user: User = Depends(current_user), db: Session = Depends(get_db)):
    hit(f"upload:{user.id}", 20, 600)
    s = get_settings()
    limit = s.max_upload_mb * 1024 * 1024
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"Files can be up to {s.max_upload_mb} MB.")
    used = db.query(func.sum(Document.size_bytes)).filter_by(user_id=user.id).scalar() or 0
    if used + len(data) > s.max_storage_mb * 1024 * 1024:
        raise HTTPException(413, f"Your {s.max_storage_mb} MB of storage is full.")
    raw_name = (file.filename or "file").replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(c for c in raw_name if c.isprintable()).strip()[-200:] or "file"
    suffix = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    try:
        if suffix in attachments.PHOTO_TYPES:
            data = attachments.photo(data)
            name = name.rsplit(".", 1)[0] + ".jpg"
            content_type, pages = "image/jpeg", []
        elif suffix in attachments.OFFICE_TYPES:
            content_type, pages = f"application/{suffix}", attachments.office(suffix, data)
        else:
            content_type, pages = documents.extract(name, data)
    except documents.UnreadableDocument as exc:
        raise HTTPException(422, str(exc)) from None
    row = Document(
        user_id=user.id,
        filename=name,
        content_type=content_type,
        size_bytes=len(data),
        pages=max(1, len(pages)),
        data=data,
    )
    db.add(row)
    db.flush()
    db.add_all(
        DocumentChunk(user_id=user.id, document_id=row.id, position=i, page=page, content=content)
        for i, (page, content) in enumerate(documents.chunk(pages))
    )
    db.commit()
    return row


@router.get("/documents/{document_id}/file", tags=["Documents"])
def download(document_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = owned(db, Document, document_id, user)
    return Response(
        row.data,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(row.filename)}"},
    )


@router.delete("/documents/{document_id}", status_code=204, tags=["Documents"])
def delete_document(
    document_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    _remove(db, Document, document_id, user)


@router.get("/notifications", response_model=list[NotificationOut], tags=["Notifications"])
def notifications(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.query(Notification).filter_by(user_id=user.id)
    return rows.order_by(Notification.created_at.desc()).limit(50).all()


@router.post("/notifications/read", status_code=204, tags=["Notifications"])
def mark_read(user: User = Depends(current_user), db: Session = Depends(get_db)):
    for row in db.query(Notification).filter_by(user_id=user.id, read=False):
        row.read = True
    db.commit()


@router.get("/push/key", tags=["Notifications"])
def push_key(user: User = Depends(current_user)):
    s = get_settings()
    return {"public_key": s.vapid_public_key if s.push_enabled else None}


@router.post("/push", status_code=204, tags=["Notifications"])
def subscribe(data: PushIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    valid = (
        data.endpoint.startswith(("ExponentPushToken[", "ExpoPushToken["))
        if data.kind == "expo"
        else _is_push_service(data.endpoint) and {"p256dh", "auth"} <= data.keys.keys()
    )
    if not valid:
        raise HTTPException(422, "That is not a valid push subscription.")
    # A device belongs to whoever signed in on it last.
    row = db.query(PushSubscription).filter_by(endpoint=data.endpoint).first()
    row = row or PushSubscription(endpoint=data.endpoint)
    row.user_id, row.kind, row.keys = user.id, data.kind, data.keys
    _save(db, row)


# Our server posts to these addresses, so only the browsers' own push services are accepted.
PUSH_HOSTS = (
    ".googleapis.com",
    ".mozilla.com",
    ".mozilla.org",
    ".push.apple.com",
    ".notify.windows.com",
)


def _is_push_service(endpoint: str) -> bool:
    from urllib.parse import urlsplit

    parts = urlsplit(endpoint)
    return parts.scheme == "https" and ("." + (parts.hostname or "")).endswith(PUSH_HOSTS)


@router.post("/push/remove", status_code=204, tags=["Notifications"])
def unsubscribe(
    data: PushRemoveIn, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    db.query(PushSubscription).filter_by(user_id=user.id, endpoint=data.endpoint).delete()
    db.commit()
