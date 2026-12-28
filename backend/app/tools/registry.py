"""The only way the assistant can act.

A tool has a name, a typed argument model, a handler and a policy. Model output is validated
against the argument model before a handler runs. Tools marked `confirm` are stored and wait
until the user approves them.
"""

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy.orm import Session

from ..models import ToolExecution, User

log = logging.getLogger("jarvis.tools")
RESULT_LIMIT = 16000


class ToolError(RuntimeError):
    """An expected failure. The message is shown to the user and to the model."""


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class NoArgs(Args):
    pass


@dataclass
class Context:
    db: Session
    user: User

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.user.profile.timezone)

    def when(self, value: str) -> datetime:
        """Read a time from the model. Without an offset it is in the user's own timezone."""
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            raise ToolError("The date must look like 2030-01-31T09:00.") from None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=self.tz)

    def show(self, value: datetime | None) -> str | None:
        return value.astimezone(self.tz).strftime("%a %d %b %Y, %H:%M") if value else None


@dataclass
class Tool:
    name: str
    description: str
    args: type[Args]
    handler: Callable[[Context, Any], Any] | None  # None: runs in the desktop app
    label: Callable[[Any], str]
    confirm: bool = False
    available: Callable[[Context], bool] = lambda ctx: True
    # Checks the request against real records and may correct its details, so that what the user
    # approves describes the actual item and not what the model called it.
    prepare: Callable[[Context, Any], Any] | None = None

    def spec(self) -> dict:
        schema = self.args.model_json_schema()
        schema.pop("title", None)
        for prop in schema.get("properties", {}).values():
            prop.pop("title", None)
        return {"name": self.name, "description": self.description, "schema": schema}


REGISTRY: dict[str, Tool] = {}


def tool(name, description, args=NoArgs, label=None, confirm=False, available=None, prepare=None):
    def wrap(handler):
        extra = {"available": available} if available else {}
        REGISTRY[name] = Tool(
            name,
            description,
            args,
            handler,
            label or (lambda a: name.replace("_", " ").capitalize()),
            confirm,
            prepare=prepare,
            **extra,
        )
        return handler

    return wrap


def parse(item: Tool, raw: str | dict) -> Args:
    try:
        data = json.loads(raw or "{}") if isinstance(raw, str) else raw
        return item.args.model_validate(data)
    except json.JSONDecodeError:
        raise ToolError("The arguments were not valid JSON.") from None
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(map(str, e['loc'])) or 'arguments'}: {e['msg']}" for e in exc.errors()[:5]
        )
        raise ToolError(f"Invalid arguments. {problems}") from None


def run(db: Session, user: User, record: ToolExecution, item: Tool, args: Args) -> ToolExecution:
    """Execute a handler and store what actually happened."""
    try:
        result = item.handler(Context(db, user), args)
        record.status = "succeeded"
        record.result = (
            result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
        )[:RESULT_LIMIT]
    except ToolError as exc:
        db.rollback()
        record.status, record.result = "failed", str(exc)
    except Exception as exc:
        db.rollback()
        log.exception("Tool %s failed", item.name, exc_info=exc)
        record.status, record.result = "failed", "The tool stopped because of an unexpected error."
    db.add(record)
    db.commit()
    return record
