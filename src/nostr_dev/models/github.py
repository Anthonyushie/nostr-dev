"""GitHub repository and event models."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import ClassVar

from sqlalchemy import Column, Index, UniqueConstraint
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.sql.schema import SchemaItem
from sqlmodel import Field, SQLModel


class GitHubEventType(StrEnum):
    """Supported GitHub event types."""

    PULL_REQUEST = "pull_request"
    RELEASE = "release"
    ISSUE = "issue"


class WatchedRepo(SQLModel, table=True):
    """A GitHub repository watched by nostr-dev."""

    __tablename__: ClassVar[str] = "watched_repos"
    __table_args__: ClassVar[tuple[UniqueConstraint]] = (
        UniqueConstraint("owner", "repo", name="uq_watched_repos_owner_repo"),
    )

    id: int | None = Field(default=None, primary_key=True)
    owner: str = Field(index=True)
    repo: str = Field(index=True)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC), index=True)


class GitHubEvent(SQLModel, table=True):
    """A GitHub event that may be published to Nostr."""

    __tablename__: ClassVar[str] = "github_events"
    __table_args__: ClassVar[tuple[SchemaItem, ...]] = (
        UniqueConstraint(
            "repo",
            "event_type",
            "external_id",
            name="uq_github_events_repo_type_external_id",
        ),
        Index("ix_github_events_event_type", "event_type"),
    )

    id: int | None = Field(default=None, primary_key=True)
    repo: str = Field(index=True)
    event_type: GitHubEventType = Field(
        sa_column=Column(
            SQLEnum(
                GitHubEventType,
                values_callable=lambda enum_type: [item.value for item in enum_type],
                create_constraint=True,
                native_enum=False,
            ),
            nullable=False,
        )
    )
    external_id: str
    title: str
    url: str
    published_to_nostr: bool = Field(default=False, index=True)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC), index=True)
