from datetime import datetime
from typing import Annotated, Literal
from zoneinfo import available_timezones

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
    field_validator,
)

from .ai.providers import PROVIDERS

_ZONES = available_timezones()


def _zone(value: str) -> str:
    if value not in _ZONES:
        raise ValueError("Unknown timezone")
    return value


def text(max_length: int, min_length: int = 1):
    return Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=min_length, max_length=max_length),
    ]


Zone = Annotated[str, AfterValidator(_zone)]
Password = Annotated[str, StringConstraints(min_length=10, max_length=128)]
Priority = Literal["low", "normal", "high"]
ChatText = text(8000, 0)
TaskStatus = Literal["todo", "in_progress", "done"]
Repeat = Literal["none", "daily", "weekly"]


class In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Patch(In):
    """Fields that are left out stay as they are. Null is refused unless a field allows it."""

    def changes(self) -> dict:
        return self.model_dump(exclude_unset=True)


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# Accounts
class RegisterIn(In):
    email: EmailStr
    password: Password
    display_name: text(80)
    timezone: Zone = "UTC"


class LoginIn(In):
    email: EmailStr
    password: Annotated[str, StringConstraints(max_length=128)]


class RefreshIn(In):
    refresh_token: str | None = None


class TokenOut(BaseModel):
    access_token: str
    expires_in: int
    # Only returned to native apps. Browsers receive it as an HttpOnly cookie instead.
    refresh_token: str | None = None


class EmailIn(In):
    email: EmailStr


class TokenIn(In):
    token: str


class ResetIn(In):
    token: str
    password: Password


class ChangePasswordIn(In):
    current_password: str
    new_password: Password


class DeleteAccountIn(In):
    password: str


class SessionOut(Out):
    id: str
    device: str
    created_at: datetime
    rotated_at: datetime
    current: bool = False


# Settings
class ProfileOut(Out):
    display_name: str
    timezone: str
    theme: str


class ProfilePatch(Patch):
    display_name: text(80) = ""
    timezone: Zone = "UTC"
    theme: Literal["dark", "light"] = "dark"


class AssistantOut(Out):
    name: str
    greeting: str
    personality: str
    tone: str
    response_length: str
    language: str
    voice: str
    speech_rate: int
    speak_replies: bool
    wake_phrase: str
    wake_enabled: bool
    memory_enabled: bool


class AssistantPatch(Patch):
    name: text(40) = ""
    greeting: text(200, 0) = ""
    personality: text(500, 0) = ""
    tone: Literal["casual", "formal"] = "casual"
    response_length: Literal["short", "detailed"] = "short"
    language: Annotated[str, StringConstraints(pattern=r"^[a-z]{2,3}(-[A-Z]{2})?$")] = "en-US"
    voice: text(120, 0) = ""
    speech_rate: Annotated[int, Field(ge=50, le=200)] = 100
    speak_replies: bool = False
    # The only phrase the bundled recogniser was trained on.
    wake_phrase: Literal["hey jarvis"] = "hey jarvis"
    wake_enabled: bool = False
    memory_enabled: bool = True


class NotificationPrefsOut(Out):
    reminders: bool
    tasks: bool
    updates: bool
    briefing: bool
    briefing_time: str


class NotificationPrefsPatch(Patch):
    reminders: bool = True
    tasks: bool = True
    updates: bool = True
    briefing: bool = False
    briefing_time: Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")] = "08:00"


class MeOut(BaseModel):
    id: str
    email: str
    role: str
    email_verified: bool
    created_at: datetime
    profile: ProfileOut
    assistant: AssistantOut
    notifications: NotificationPrefsOut


# Conversations
class ToolExecutionOut(Out):
    id: str
    conversation_id: str | None
    message_id: str | None
    tool: str
    label: str
    arguments: dict
    status: str
    result: str
    created_at: datetime


class AttachmentOut(Out):
    id: str
    filename: str
    content_type: str


class MessageOut(Out):
    id: str
    conversation_id: str
    role: str
    content: str
    status: str
    created_at: datetime
    attachments: list[AttachmentOut] = []
    tools: list[ToolExecutionOut] = []


class ConversationOut(Out):
    id: str
    title: str
    created_at: datetime
    updated_at: datetime
    snippet: str = ""


class ConversationDetail(ConversationOut):
    summary: str
    messages: list[MessageOut] = []


class RenameIn(In):
    title: text(120)


class ChatIn(In):
    text: ChatText = ""
    conversation_id: str | None = None
    attachments: list[str] = Field(default=[], max_length=5)


class ChatOut(BaseModel):
    conversation_id: str
    message: MessageOut


class DecisionIn(In):
    approve: bool


# Personal data
class MemoryIn(In):
    content: text(500)


class MemoryOut(Out):
    id: str
    content: str
    source: str
    created_at: datetime


class TaskIn(In):
    title: text(200)
    notes: text(5000, 0) = ""
    list_name: text(60) = "Personal"
    priority: Priority = "normal"
    due_at: AwareDatetime | None = None


class TaskPatch(Patch):
    title: text(200) = ""
    notes: text(5000, 0) = ""
    list_name: text(60) = ""
    priority: Priority = "normal"
    status: TaskStatus = "todo"
    due_at: AwareDatetime | None = None


class TaskOut(Out):
    id: str
    title: str
    notes: str
    list_name: str
    priority: str
    status: str
    due_at: datetime | None
    completed_at: datetime | None
    created_at: datetime


class ReminderIn(In):
    text: text(300)
    remind_at: AwareDatetime
    repeat: Repeat = "none"


class ReminderPatch(Patch):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)] = (
        ""
    )
    remind_at: AwareDatetime = None
    repeat: Repeat = "none"
    status: Literal["scheduled", "dismissed"] = "scheduled"


class ReminderOut(Out):
    id: str
    text: str
    remind_at: datetime
    repeat: str
    status: str


class TodayOut(BaseModel):
    tasks: list[TaskOut]
    overdue: list[TaskOut]
    reminders: list[ReminderOut]
    undated: int


class DocumentOut(Out):
    id: str
    filename: str
    content_type: str
    size_bytes: int
    pages: int
    created_at: datetime


# Integrations and notifications
class IntegrationOut(BaseModel):
    service: str
    available: bool
    connected: bool
    account: str = ""
    provider: str = ""
    model: str = ""


class LlmKeyIn(In):
    provider: str
    model: text(120)
    api_key: text(400, 8)

    @field_validator("provider")
    @classmethod
    def known(cls, value):
        if value not in PROVIDERS:
            raise ValueError("Unknown provider")
        return value


class OAuthCompleteIn(In):
    state: str
    code: str


class PushIn(In):
    kind: Literal["web", "expo"]
    endpoint: text(700)
    keys: dict[str, str] = {}


class PushRemoveIn(In):
    endpoint: str


class NotificationOut(Out):
    id: str
    kind: str
    title: str
    body: str
    read: bool
    created_at: datetime


# Administration
class AdminUserOut(BaseModel):
    id: str
    email: str
    display_name: str
    role: str
    is_active: bool
    email_verified: bool
    daily_message_limit: int | None
    created_at: datetime
    last_seen_at: datetime | None
    messages_30d: int


class AdminUserPatch(Patch):
    is_active: bool = True
    role: Literal["user", "admin"] = "user"
    daily_message_limit: Annotated[int, Field(ge=0, le=100000)] | None = None


class AppSettingsPatch(Patch):
    registration_open: bool = True
    daily_message_limit: Annotated[int, Field(ge=0, le=100000)] | None = None
    announcement: text(300, 0) = ""
