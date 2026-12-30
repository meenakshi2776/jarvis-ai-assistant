import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, deferred, mapped_column, relationship

from .db import Base, UTCDateTime, utcnow


def new_id() -> str:
    return str(uuid.uuid4())


class PK:
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)


class Timestamps:
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class Owned:
    """Mixin for every record that belongs to exactly one account."""

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)


class User(PK, Timestamps, Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint("role IN ('user','admin')", name="role"),)

    email: Mapped[str] = mapped_column(String(320), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(10), default="user")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    # NULL means the global limit applies.
    daily_message_limit: Mapped[int | None] = mapped_column(Integer)
    last_seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    profile: Mapped["Profile"] = relationship(cascade="all, delete-orphan", passive_deletes=True)
    assistant: Mapped["AssistantSettings"] = relationship(
        cascade="all, delete-orphan", passive_deletes=True
    )
    notifications: Mapped["NotificationPreferences"] = relationship(
        cascade="all, delete-orphan", passive_deletes=True
    )


class Profile(PK, Timestamps, Base):
    __tablename__ = "user_profiles"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    display_name: Mapped[str] = mapped_column(String(80))
    timezone: Mapped[str] = mapped_column(String(64), default="UTC")
    theme: Mapped[str] = mapped_column(String(10), default="dark")


class AssistantSettings(PK, Timestamps, Base):
    __tablename__ = "assistant_settings"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    name: Mapped[str] = mapped_column(String(40), default="JARVIS")
    greeting: Mapped[str] = mapped_column(String(200), default="")
    personality: Mapped[str] = mapped_column(String(500), default="")
    tone: Mapped[str] = mapped_column(String(10), default="casual")
    response_length: Mapped[str] = mapped_column(String(10), default="short")
    language: Mapped[str] = mapped_column(String(10), default="en-US")
    voice: Mapped[str] = mapped_column(String(120), default="")
    speech_rate: Mapped[int] = mapped_column(Integer, default=100)  # percent of normal speed
    speak_replies: Mapped[bool] = mapped_column(Boolean, default=False)
    wake_phrase: Mapped[str] = mapped_column(String(40), default="hey jarvis")
    wake_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    memory_enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class NotificationPreferences(PK, Timestamps, Base):
    __tablename__ = "notification_preferences"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    reminders: Mapped[bool] = mapped_column(Boolean, default=True)
    tasks: Mapped[bool] = mapped_column(Boolean, default=True)
    updates: Mapped[bool] = mapped_column(Boolean, default=True)
    briefing: Mapped[bool] = mapped_column(Boolean, default=False)
    briefing_time: Mapped[str] = mapped_column(String(5), default="08:00")
    last_briefing_on: Mapped[str | None] = mapped_column(String(10))


class AuthSession(PK, Owned, Base):
    __tablename__ = "auth_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    previous_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    rotated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    device: Mapped[str] = mapped_column(String(120), default="")


class EmailToken(PK, Owned, Base):
    __tablename__ = "email_tokens"
    purpose: Mapped[str] = mapped_column(String(10))  # verify | reset
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)


class Conversation(PK, Owned, Timestamps, Base):
    __tablename__ = "conversations"
    __table_args__ = (Index("ix_conversations_user_updated", "user_id", "updated_at"),)
    title: Mapped[str] = mapped_column(String(120), default="New conversation")
    summary: Mapped[str] = mapped_column(Text, default="")
    # Messages up to this time are covered by `summary` and no longer sent verbatim.
    summarised_until: Mapped[datetime | None] = mapped_column(UTCDateTime)


class Message(PK, Owned, Base):
    __tablename__ = "messages"
    __table_args__ = (
        CheckConstraint("role IN ('user','assistant')", name="role"),
        Index("ix_messages_conversation_created", "conversation_id", "created_at"),
    )
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(10))
    content: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(12), default="complete")  # complete|interrupted
    # [{"id", "filename", "content_type"}]: a snapshot, so the message still names deleted files.
    attachments: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Memory(PK, Owned, Timestamps, Base):
    __tablename__ = "memories"
    content: Mapped[str] = mapped_column(String(500))
    source: Mapped[str] = mapped_column(String(10), default="user")  # user | assistant


class Task(PK, Owned, Timestamps, Base):
    __tablename__ = "tasks"
    __table_args__ = (
        CheckConstraint("status IN ('todo','in_progress','done')", name="status"),
        CheckConstraint("priority IN ('low','normal','high')", name="priority"),
        Index("ix_tasks_user_status_due", "user_id", "status", "due_at"),
    )
    title: Mapped[str] = mapped_column(String(200))
    notes: Mapped[str] = mapped_column(Text, default="")
    list_name: Mapped[str] = mapped_column(String(60), default="Personal")
    status: Mapped[str] = mapped_column(String(12), default="todo")
    priority: Mapped[str] = mapped_column(String(8), default="normal")
    due_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    due_notified: Mapped[bool] = mapped_column(Boolean, default=False)


class Reminder(PK, Owned, Timestamps, Base):
    __tablename__ = "reminders"
    __table_args__ = (
        CheckConstraint("status IN ('scheduled','delivered','dismissed')", name="status"),
        CheckConstraint("repeat IN ('none','daily','weekly')", name="repeat"),
        Index("ix_reminders_status_at", "status", "remind_at"),
    )
    text: Mapped[str] = mapped_column(String(300))
    remind_at: Mapped[datetime] = mapped_column(UTCDateTime)
    repeat: Mapped[str] = mapped_column(String(8), default="none")
    status: Mapped[str] = mapped_column(String(10), default="scheduled")


class Document(PK, Owned, Base):
    __tablename__ = "documents"
    filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(60))
    size_bytes: Mapped[int] = mapped_column(Integer)
    pages: Mapped[int] = mapped_column(Integer, default=1)
    # Kept in the database because free hosts wipe local disks. Loaded only for downloads.
    data: Mapped[bytes] = deferred(mapped_column(LargeBinary, nullable=False))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class DocumentChunk(PK, Owned, Base):
    __tablename__ = "document_chunks"
    __table_args__ = (UniqueConstraint("document_id", "position"),)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer)
    page: Mapped[int] = mapped_column(Integer, default=1)
    content: Mapped[str] = mapped_column(Text)


class Integration(PK, Owned, Timestamps, Base):
    """A connected Google service, or a language-model key the user added."""

    __tablename__ = "integrations"
    __table_args__ = (UniqueConstraint("user_id", "service"),)
    service: Mapped[str] = mapped_column(String(20))  # gmail | google_calendar | llm
    account: Mapped[str] = mapped_column(String(320), default="")
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    secret: Mapped[str] = mapped_column(Text)  # encrypted JSON


class PushSubscription(PK, Owned, Base):
    __tablename__ = "push_subscriptions"
    kind: Mapped[str] = mapped_column(String(6))  # web | expo
    endpoint: Mapped[str] = mapped_column(String(700), unique=True)
    keys: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Notification(PK, Owned, Base):
    __tablename__ = "notifications"
    __table_args__ = (Index("ix_notifications_user_created", "user_id", "created_at"),)
    kind: Mapped[str] = mapped_column(String(10))  # reminder | task | briefing | update
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text, default="")
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class ToolExecution(PK, Owned, Timestamps, Base):
    __tablename__ = "tool_executions"
    __table_args__ = (Index("ix_tool_executions_user_created", "user_id", "created_at"),)
    conversation_id: Mapped[str | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    message_id: Mapped[str | None] = mapped_column(ForeignKey("messages.id", ondelete="SET NULL"))
    tool: Mapped[str] = mapped_column(String(60))
    label: Mapped[str] = mapped_column(String(300), default="")
    arguments: Mapped[dict] = mapped_column(JSON, default=dict)
    # running | succeeded | failed | needs_confirmation | declined
    status: Mapped[str] = mapped_column(String(20), default="running")
    result: Mapped[str] = mapped_column(Text, default="")


class UsageDay(PK, Owned, Base):
    __tablename__ = "usage_statistics"
    __table_args__ = (UniqueConstraint("user_id", "day"),)
    day: Mapped[str] = mapped_column(String(10), index=True)
    messages: Mapped[int] = mapped_column(Integer, default=0)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    tool_calls: Mapped[int] = mapped_column(Integer, default=0)


class AuditLog(PK, Base):
    __tablename__ = "audit_logs"
    user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    action: Mapped[str] = mapped_column(String(60))
    detail: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)


class ErrorLog(PK, Base):
    __tablename__ = "error_logs"
    request_id: Mapped[str] = mapped_column(String(36), default="")
    source: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(120))
    location: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)


class AppSetting(Base):
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[dict | list | str | int | bool | None] = mapped_column(JSON)
