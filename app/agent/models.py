from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdentityMixin


class Conversation(IdentityMixin, Base):
    __tablename__ = "agent_conversations"
    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # Project deletion deletes its private conversation rather than turning it into workspace context.
    project_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(120))
    revision: Mapped[int] = mapped_column(Integer, default=0)
    lease_token: Mapped[UUID | None]
    busy_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AgentEvent(IdentityMixin, Base):
    __tablename__ = "agent_events"
    __table_args__ = (
        UniqueConstraint("conversation_id", "client_request_id"),
        CheckConstraint(
            "state IN ('working','pending','completed','failed','cancelled','uncertain')",
            name="state",
        ),
    )
    conversation_id: Mapped[UUID] = mapped_column(
        ForeignKey("agent_conversations.id", ondelete="CASCADE"), index=True
    )
    client_request_id: Mapped[UUID | None]
    kind: Mapped[str] = mapped_column(String(20))
    state: Mapped[str] = mapped_column(String(20))
    payload: Mapped[dict] = mapped_column(JSON)
    revision: Mapped[int]
    input_hash: Mapped[str | None] = mapped_column(String(64))
    auth_hash: Mapped[str | None] = mapped_column(String(64))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Attachment(IdentityMixin, Base):
    __tablename__ = "agent_attachments"
    conversation_id: Mapped[UUID] = mapped_column(
        ForeignKey("agent_conversations.id", ondelete="CASCADE"), index=True
    )
    project_id: Mapped[UUID | None] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(128))
    content_type: Mapped[str] = mapped_column(String(128))
    size: Mapped[int]
    sha256: Mapped[str] = mapped_column(String(64))
