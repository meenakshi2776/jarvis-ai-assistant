import asyncio
import contextlib
import logging

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    WebSocket,
    WebSocketDisconnect,
)
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..ai import engine
from ..ai.providers import ProviderError
from ..config import get_settings
from ..db import get_db, utcnow
from ..limits import hit, take_message
from ..models import Conversation, Message, ToolExecution, User
from ..schemas import (
    ChatIn,
    ChatOut,
    ConversationDetail,
    ConversationOut,
    DecisionIn,
    MessageOut,
    RenameIn,
    ToolExecutionOut,
)
from ..security import authenticate, current_user, owned
from ..services.hub import Connection, hub
from ..tools.registry import REGISTRY

log = logging.getLogger("jarvis.chat")
router = APIRouter(tags=["Conversations"])


def admit(db: Session, user_id: str) -> None:
    """Rate limit, then count the message. People with their own key have no daily limit."""
    hit(f"chat:{user_id}", 20, 60)
    if not engine.has_own_key(db, user_id):
        if not get_settings().llm_provider:
            engine.provider_for(db, user_id)  # raises the explanation
        take_message(db, db.get(User, user_id))


@router.post("/api/chat", response_model=ChatOut)
async def chat(data: ChatIn, tasks: BackgroundTasks, user: User = Depends(current_user)):
    """One message, one complete answer. Clients that stream use the WebSocket instead."""
    try:
        await engine.in_db(admit, user.id)
        result = await engine.chat(
            user.id, data.text, data.conversation_id, attachments=data.attachments
        )
    except ProviderError as exc:
        raise HTTPException(502, str(exc)) from None
    tasks.add_task(engine.summarise_if_long, user.id, result["conversation_id"])
    return result


@router.get("/api/conversations", response_model=list[ConversationOut])
def list_conversations(
    q: str = "",
    limit: int = 50,
    offset: int = 0,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    rows = db.query(Conversation).filter(Conversation.user_id == user.id)
    q = q.strip()[:100]
    matches = {}
    if q:
        like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        hits = (
            db.query(Message.conversation_id, Message.content)
            .filter(Message.user_id == user.id, Message.content.ilike(like, escape="\\"))
            .order_by(Message.created_at.desc())
            .limit(500)
        )
        for conversation_id, content in hits:
            matches.setdefault(conversation_id, content)
        rows = rows.filter(
            or_(Conversation.title.ilike(like, escape="\\"), Conversation.id.in_(matches))
        )
    rows = rows.order_by(Conversation.updated_at.desc())
    out = []
    for row in rows.offset(max(offset, 0)).limit(min(max(limit, 1), 100)):
        item = ConversationOut.model_validate(row)
        if row.id in matches:
            content = matches[row.id]
            at = max(content.lower().find(q.lower()) - 40, 0)
            item.snippet = ("…" if at else "") + content[at : at + 140]
        out.append(item)
    return out


@router.get("/api/conversations/{conversation_id}", response_model=ConversationDetail)
def get_conversation(
    conversation_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    row = owned(db, Conversation, conversation_id, user)
    out = ConversationDetail.model_validate(row)
    tools: dict[str, list] = {}
    records = db.query(ToolExecution).filter_by(conversation_id=row.id, user_id=user.id)
    for record in records.order_by(ToolExecution.created_at):
        tools.setdefault(record.message_id, []).append(ToolExecutionOut.model_validate(record))
    messages = db.query(Message).filter_by(conversation_id=row.id, user_id=user.id)
    for message in messages.order_by(Message.created_at, Message.id):
        item = MessageOut.model_validate(message)
        item.tools = tools.get(message.id, [])
        out.messages.append(item)
    return out


@router.patch("/api/conversations/{conversation_id}", response_model=ConversationOut)
def rename(
    conversation_id: str,
    data: RenameIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    row = owned(db, Conversation, conversation_id, user)
    row.title = data.title
    db.commit()
    return row


@router.delete("/api/conversations/{conversation_id}", status_code=204)
def delete(conversation_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.delete(owned(db, Conversation, conversation_id, user))
    db.commit()


@router.get("/api/activity", response_model=list[ToolExecutionOut])
def activity(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """What the assistant has done, newest first."""
    rows = db.query(ToolExecution).filter_by(user_id=user.id)
    return rows.order_by(ToolExecution.created_at.desc()).limit(100).all()


@router.post("/api/activity/{execution_id}/decision", response_model=ToolExecutionOut)
def decide(
    execution_id: str,
    data: DecisionIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    record = owned(db, ToolExecution, execution_id, user)
    if record.status != "needs_confirmation":
        raise HTTPException(409, "This was already decided.")
    return engine.confirm(db, user, record, data.approve)


@router.websocket("/api/ws")
async def live(socket: WebSocket):
    """Streaming chat, live updates and desktop actions.

    The access token is the first message rather than part of the address, because addresses end
    up in logs.
    """
    origin = socket.headers.get("origin")
    s = get_settings()
    allowed = {s.public_url.rstrip("/"), *(o.strip() for o in s.cors_origins.split(","))}
    if origin and origin not in allowed:
        await socket.close(4403)
        return
    await socket.accept()
    try:
        hello = await asyncio.wait_for(socket.receive_json(), 10)
        user, session = await engine.in_db(authenticate, str(hello.get("token", "")))
    except Exception:
        with contextlib.suppress(Exception):
            await socket.close(4401)
        return
    conn = Connection(socket, user.id, session.id)
    if hello.get("client") == "desktop":
        conn.client = "desktop"
        conn.desktop_tools = [
            t for t in hello.get("desktop_tools", []) if t in REGISTRY and not REGISTRY[t].handler
        ]
    hub.add(conn)
    await conn.send({"type": "ready"})
    turn: asyncio.Task | None = None
    tidying: set[asyncio.Task] = set()
    answering = False

    async def answer(text: str, conversation_id: str | None, files: list[str]):
        nonlocal answering
        try:
            await engine.in_db(admit, user.id)
            result = await engine.chat(user.id, text, conversation_id, conn.send, conn, files)
            # Free before the client hears about it, so that an immediate next message is accepted.
            answering = False
            await conn.send({"type": "chat.done", **result})
            job = asyncio.create_task(engine.summarise_if_long(user.id, result["conversation_id"]))
            tidying.add(job)
            job.add_done_callback(tidying.discard)
        except asyncio.CancelledError:
            answering = False
            await conn.send({"type": "chat.stopped"})
        except (ProviderError, HTTPException) as exc:
            answering = False
            detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
            await conn.send({"type": "chat.error", "detail": detail})
        except Exception:
            answering = False
            log.exception("Chat turn failed")
            await conn.send(
                {"type": "chat.error", "detail": "Something went wrong. Your message was saved."}
            )

    try:
        while True:
            data = await socket.receive_json()
            kind = data.get("type")
            if kind == "chat":
                text = str(data.get("text", "")).strip()
                files = data.get("attachments") or []
                if len(text) > 8000 or not (text or files) or not isinstance(files, list):
                    await conn.send(
                        {"type": "chat.error", "detail": "Messages can have 1 to 8000 characters."}
                    )
                elif answering:
                    await conn.send(
                        {"type": "chat.error", "detail": "An answer is already being written."}
                    )
                else:
                    answering = True
                    turn = asyncio.create_task(
                        answer(text, data.get("conversation_id") or None, files)
                    )
            elif kind == "chat.cancel":
                if answering and turn:
                    turn.cancel()
            elif kind == "desktop.result":
                future = conn.pending.get(data.get("id"))
                if future and not future.done():
                    future.set_result(
                        {"ok": bool(data.get("ok")), "result": data.get("result", "")}
                    )
            elif kind == "ping":
                await conn.send({"type": "pong", "time": utcnow().isoformat()})
    except (WebSocketDisconnect, RuntimeError, ValueError, AttributeError):
        pass
    finally:
        hub.remove(conn)
        # A turn that is under way still finishes, so the answer is there after reconnecting.
