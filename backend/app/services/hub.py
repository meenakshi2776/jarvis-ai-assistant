"""Live connections. Pushes "changed" events so that every device refetches what moved."""

import asyncio
import logging
import uuid
from dataclasses import dataclass, field

from fastapi import WebSocket
from sqlalchemy import event
from sqlalchemy.orm import Session

from .. import models

log = logging.getLogger("jarvis.hub")

ENTITIES = {
    models.Conversation: "conversations",
    models.Message: "conversations",
    models.Task: "tasks",
    models.Reminder: "reminders",
    models.Memory: "memories",
    models.Document: "documents",
    models.Integration: "integrations",
    models.Notification: "notifications",
    models.ToolExecution: "activity",
    models.AssistantSettings: "settings",
    models.Profile: "settings",
    models.NotificationPreferences: "settings",
}


@dataclass(eq=False)
class Connection:
    socket: WebSocket
    user_id: str
    session_id: str
    client: str = "web"
    desktop_tools: list[str] = field(default_factory=list)
    pending: dict[str, asyncio.Future] = field(default_factory=dict)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def send(self, payload: dict) -> bool:
        try:
            async with self.lock:
                await self.socket.send_json(payload)
            return True
        except Exception:  # the peer went away; the receive loop cleans up
            return False

    async def desktop_action(self, tool: str, arguments: dict, timeout: float = 90) -> dict:
        """Ask the desktop app on the other end to act, and wait for what really happened."""
        action_id = str(uuid.uuid4())
        future = asyncio.get_running_loop().create_future()
        self.pending[action_id] = future
        try:
            sent = await self.send(
                {"type": "desktop.action", "id": action_id, "tool": tool, "arguments": arguments}
            )
            if not sent:
                return {"ok": False, "result": "The desktop app disconnected."}
            return await asyncio.wait_for(future, timeout)
        except TimeoutError:
            return {"ok": False, "result": "The desktop app did not answer in time."}
        finally:
            self.pending.pop(action_id, None)


class Hub:
    def __init__(self):
        self.connections: dict[str, set[Connection]] = {}
        self.loop: asyncio.AbstractEventLoop | None = None

    def add(self, conn: Connection) -> None:
        self.connections.setdefault(conn.user_id, set()).add(conn)

    def remove(self, conn: Connection) -> None:
        peers = self.connections.get(conn.user_id, set())
        peers.discard(conn)
        if not peers:
            self.connections.pop(conn.user_id, None)
        for future in conn.pending.values():
            if not future.done():
                future.set_result({"ok": False, "result": "The desktop app disconnected."})

    @property
    def count(self) -> int:
        return sum(len(c) for c in self.connections.values())

    def _schedule(self, coroutine_factory) -> None:
        if self.loop and self.loop.is_running():
            self.loop.call_soon_threadsafe(lambda: self.loop.create_task(coroutine_factory()))

    def changed(self, user_id: str, entities: list[str]) -> None:
        async def push():
            for conn in list(self.connections.get(user_id, ())):
                await conn.send({"type": "changed", "entities": entities})

        self._schedule(push)

    def end_session(self, user_id: str, session_id: str | None = None) -> None:
        async def close():
            for conn in list(self.connections.get(user_id, ())):
                if session_id in (None, conn.session_id):
                    try:
                        await conn.socket.close(4401)
                    except RuntimeError:
                        pass

        self._schedule(close)


hub = Hub()


@event.listens_for(Session, "after_flush")
def _collect(session: Session, _):
    changes = session.info.setdefault("changes", {})
    ended = session.info.setdefault("ended", set())
    for obj in [*session.new, *session.dirty, *session.deleted]:
        entity = ENTITIES.get(type(obj))
        if entity:
            changes.setdefault(obj.user_id, set()).add(entity)
    for obj in session.deleted:
        if isinstance(obj, models.AuthSession):
            ended.add((obj.user_id, obj.id))
        elif isinstance(obj, models.User):
            ended.add((obj.id, None))


@event.listens_for(Session, "after_commit")
def _publish(session: Session):
    for user_id, entities in session.info.pop("changes", {}).items():
        hub.changed(user_id, sorted(entities))
    for user_id, session_id in session.info.pop("ended", set()):
        hub.end_session(user_id, session_id)


@event.listens_for(Session, "after_rollback")
def _discard(session: Session):
    session.info.pop("changes", None)
    session.info.pop("ended", None)
