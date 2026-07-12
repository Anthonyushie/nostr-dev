from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from nostr_dev.config import AppConfig
from nostr_dev.db import create_db_engine
from nostr_dev.models import GitHubEvent, GitHubEventType, Key, Notification, Relay, WatchedRepo


def _alembic_config() -> Config:
    return Config("alembic.ini")


def _upgrade_temp_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db_path = tmp_path / "nostr-dev.sqlite"
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("NOSTR_DEV_DB_PATH", str(db_path))
    command.upgrade(_alembic_config(), "head")
    return db_path


def test_initial_migration_accepts_one_row_per_table(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = _upgrade_temp_db(tmp_path, monkeypatch)
    engine = create_db_engine(AppConfig(db_path=db_path))

    with Session(engine) as session:
        key = Key(npub="npub1example")
        relay = Relay(url="wss://relay.example")
        watched_repo = WatchedRepo(owner="octocat", repo="hello-world")
        github_event = GitHubEvent(
            repo="octocat/hello-world",
            event_type=GitHubEventType.PULL_REQUEST,
            external_id="123",
            title="Add the thing",
            url="https://github.com/octocat/hello-world/pull/123",
        )

        session.add(key)
        session.add(relay)
        session.add(watched_repo)
        session.add(github_event)
        session.commit()
        session.refresh(github_event)

        notification = Notification(
            content="Pull request opened: Add the thing",
            github_event_id=github_event.id,
        )
        session.add(notification)
        session.commit()

        assert session.exec(select(Key)).one().npub == "npub1example"
        assert session.exec(select(Relay)).one().url == "wss://relay.example"
        assert session.exec(select(WatchedRepo)).one().owner == "octocat"
        assert session.exec(select(GitHubEvent)).one().event_type is GitHubEventType.PULL_REQUEST
        assert session.exec(select(Notification)).one().github_event_id == github_event.id

        stored_event_type = (
            session.connection()
            .execute(text("select event_type from github_events where external_id = '123'"))
            .scalar_one()
        )
        assert stored_event_type == "pull_request"


@pytest.mark.parametrize(
    ("first", "duplicate"),
    [
        (Key(npub="npub1duplicate"), Key(npub="npub1duplicate")),
        (Relay(url="wss://duplicate-relay.example"), Relay(url="wss://duplicate-relay.example")),
        (
            WatchedRepo(owner="octocat", repo="duplicate"),
            WatchedRepo(owner="octocat", repo="duplicate"),
        ),
    ],
)
def test_initial_migration_rejects_unique_duplicates(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    first: Key | Relay | WatchedRepo,
    duplicate: Key | Relay | WatchedRepo,
) -> None:
    db_path = _upgrade_temp_db(tmp_path, monkeypatch)
    engine = create_db_engine(AppConfig(db_path=db_path))

    with Session(engine) as session:
        session.add(first)
        session.commit()

        session.add(duplicate)
        with pytest.raises(IntegrityError):
            session.commit()


def test_initial_migration_rejects_duplicate_github_events(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = _upgrade_temp_db(tmp_path, monkeypatch)
    engine = create_db_engine(AppConfig(db_path=db_path))

    first = GitHubEvent(
        repo="octocat/hello-world",
        event_type=GitHubEventType.RELEASE,
        external_id="v1.0.0",
        title="v1.0.0",
        url="https://github.com/octocat/hello-world/releases/tag/v1.0.0",
    )
    duplicate = GitHubEvent(
        repo="octocat/hello-world",
        event_type=GitHubEventType.RELEASE,
        external_id="v1.0.0",
        title="v1.0.0 again",
        url="https://github.com/octocat/hello-world/releases/tag/v1.0.0",
    )

    with Session(engine) as session:
        session.add(first)
        session.commit()

        session.add(duplicate)
        with pytest.raises(IntegrityError):
            session.commit()
