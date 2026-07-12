from datetime import UTC, datetime
from pathlib import Path

import httpx
import respx
from sqlmodel import Session, SQLModel, select
from typer.testing import CliRunner

from nostr_dev.cli import app
from nostr_dev.config import AppConfig
from nostr_dev.db import create_db_engine
from nostr_dev.models import GitHubEvent, GitHubEventType, Key, Notification, Relay, WatchedRepo
from nostr_dev.secrets import SecretStore
from nostr_dev.services.nostr import generate_keypair


class FakeSecretStore(SecretStore):
    def __init__(self, values: dict[str, str]) -> None:
        self.values = values

    def get(self, key: str) -> str | None:
        return self.values.get(key)

    def set(self, key: str, value: str) -> None:
        self.values[key] = value

    def delete(self, key: str) -> None:
        self.values.pop(key, None)


def prepare_sync_db(tmp_path: Path, monkeypatch, repos: list[tuple[str, str]]) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.delenv("NOSTR_DEV_DB_PATH", raising=False)
    keypair = generate_keypair()
    store = FakeSecretStore({"github_token": "ghp_valid", keypair.npub: keypair.nsec})
    monkeypatch.setattr("nostr_dev.commands.github.get_secret_store", lambda: store)
    engine = create_db_engine(AppConfig(db_path=tmp_path / ".nostr-dev" / "db.sqlite"))
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(Key(npub=keypair.npub))
        session.add(Relay(url="wss://relay.example"))
        for owner, repo in repos:
            session.add(
                WatchedRepo(
                    owner=owner,
                    repo=repo,
                    created_at=datetime(2026, 1, 1, tzinfo=UTC),
                )
            )
        session.commit()
    engine.dispose()


def mock_repo_events(owner: str, repo: str, *, fail: bool = False) -> None:
    base = f"https://api.github.com/repos/{owner}/{repo}"
    if fail:
        respx.get(f"{base}/pulls").mock(return_value=httpx.Response(500))
        respx.get(f"{base}/releases").mock(return_value=httpx.Response(500))
        respx.get(f"{base}/issues").mock(return_value=httpx.Response(500))
        return
    respx.get(f"{base}/pulls").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "number": 1,
                    "title": "Improve package relay",
                    "html_url": f"{base}/pull/1",
                    "created_at": "2026-07-12T10:00:00Z",
                    "updated_at": "2026-07-12T10:00:00Z",
                }
            ],
        )
    )
    respx.get(f"{base}/releases").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "id": 2,
                    "tag_name": "v1.0.0",
                    "name": "v1.0.0",
                    "html_url": f"{base}/releases/tag/v1.0.0",
                    "published_at": "2026-07-12T11:00:00Z",
                }
            ],
        )
    )
    respx.get(f"{base}/issues").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "number": 3,
                    "title": "Fix issue sync",
                    "html_url": f"{base}/issues/3",
                    "created_at": "2026-07-12T12:00:00Z",
                    "updated_at": "2026-07-12T12:00:00Z",
                }
            ],
        )
    )


def install_fake_publish(monkeypatch) -> None:
    async def fake_publish(_event: GitHubEvent, _nsec: str, _relay_urls: list[str]) -> str:
        return "nostr-event-id"

    monkeypatch.setattr("nostr_dev.commands.github._publish_github_event", fake_publish)


@respx.mock
def test_github_sync_is_idempotent(tmp_path: Path, monkeypatch) -> None:
    prepare_sync_db(tmp_path, monkeypatch, [("octocat", "hello-world")])
    install_fake_publish(monkeypatch)
    mock_repo_events("octocat", "hello-world")
    runner = CliRunner()

    first = runner.invoke(app, ["github", "sync"])
    second = runner.invoke(app, ["github", "sync"])

    assert first.exit_code == 0
    assert "3 new events found, 3 published to Nostr" in first.stdout
    assert second.exit_code == 0
    assert "0 new events found, 0 published to Nostr" in second.stdout
    engine = create_db_engine(AppConfig(db_path=tmp_path / ".nostr-dev" / "db.sqlite"))
    with Session(engine) as session:
        assert len(session.exec(select(GitHubEvent)).all()) == 3
        assert len(session.exec(select(Notification)).all()) == 3
    engine.dispose()


@respx.mock
def test_github_sync_partial_failure_continues(tmp_path: Path, monkeypatch) -> None:
    prepare_sync_db(tmp_path, monkeypatch, [("octocat", "hello-world"), ("bad", "repo")])
    install_fake_publish(monkeypatch)
    mock_repo_events("octocat", "hello-world")
    mock_repo_events("bad", "repo", fail=True)

    result = CliRunner().invoke(app, ["github", "sync"])

    assert result.exit_code == 0
    assert "3 new events found, 3 published to Nostr" in result.stdout
    assert "bad/repo" in result.stdout


def test_github_inbox_filters_unpublished(tmp_path: Path, monkeypatch) -> None:
    prepare_sync_db(tmp_path, monkeypatch, [])
    engine = create_db_engine(AppConfig(db_path=tmp_path / ".nostr-dev" / "db.sqlite"))
    with Session(engine) as session:
        session.add(
            GitHubEvent(
                repo="octocat/hello-world",
                event_type=GitHubEventType.ISSUE,
                external_id="1",
                title="Issue #1 unpublished",
                url="https://github.com/octocat/hello-world/issues/1",
                published_to_nostr=False,
            )
        )
        session.add(
            GitHubEvent(
                repo="octocat/hello-world",
                event_type=GitHubEventType.RELEASE,
                external_id="2",
                title="Release published",
                url="https://github.com/octocat/hello-world/releases/tag/v1",
                published_to_nostr=True,
            )
        )
        session.commit()
    engine.dispose()

    default_result = CliRunner().invoke(app, ["github", "inbox"])
    all_result = CliRunner().invoke(app, ["github", "inbox", "--all"])

    assert default_result.exit_code == 0
    assert "Issue #1" in default_result.stdout
    assert "unpublished" in default_result.stdout
    assert "Release published" not in default_result.stdout
    assert all_result.exit_code == 0
    assert "Issue #1" in all_result.stdout
    assert "unpublished" in all_result.stdout
    assert "Release" in all_result.stdout
    assert "published" in all_result.stdout
