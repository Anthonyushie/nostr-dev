"""Nostr key metadata models."""

from datetime import UTC, datetime
from typing import ClassVar

from sqlmodel import Field, SQLModel


class Key(SQLModel, table=True):
    """Public metadata for a Nostr key."""

    __tablename__: ClassVar[str] = "keys"

    id: int | None = Field(default=None, primary_key=True)
    npub: str = Field(unique=True, index=True)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC), index=True)
