"""Nostr relay models."""

from datetime import datetime
from typing import ClassVar

from sqlmodel import Field, SQLModel


class Relay(SQLModel, table=True):
    """A Nostr relay endpoint and health metadata."""

    __tablename__: ClassVar[str] = "relays"

    id: int | None = Field(default=None, primary_key=True)
    url: str = Field(unique=True, index=True)
    latency_ms: int | None = None
    last_seen: datetime | None = Field(default=None, index=True)
    is_active: bool = Field(default=True, index=True)
