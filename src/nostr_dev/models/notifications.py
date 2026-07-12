"""Notification models."""

from datetime import UTC, datetime
from typing import ClassVar

from sqlmodel import Field, SQLModel


class Notification(SQLModel, table=True):
    """A notification derived from a GitHub event."""

    __tablename__: ClassVar[str] = "notifications"

    id: int | None = Field(default=None, primary_key=True)
    content: str
    nostr_event_id: str | None = Field(default=None, index=True)
    github_event_id: int | None = Field(default=None, foreign_key="github_events.id", index=True)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC), index=True)
