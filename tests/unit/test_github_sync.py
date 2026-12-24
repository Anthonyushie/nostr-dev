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


def mock_repo(owner: str, repo: str, *, private: bool = False) -> None:
    respx.get(f"https://api.github.com/repos/{owner}/{repo}").mock(
        return_value=httpx.Response(
            200,
            json={
                "name": repo,
                "full_name": f"{owner}/{repo}",
                "html_url": f"https://github.com/{owner}/{repo}",
                "owner": {"login": owner},
                "private": private,
            },
        )
    )


def mock_repo_items(
    owner: str,
    repo: str,
    *,
    pulls: list[dict[str, object]] | None = None,
    releases: list[dict[str, object]] | None = None,
    issues: list[dict[str, object]] | None = None,
) -> None:
    base = f"https://api.github.com/repos/{owner}/{repo}"
    respx.get(f"{base}/pulls").mock(return_value=httpx.Response(200, json=pulls or []))
    respx.get(f"{base}/releases").mock(return_value=httpx.Response(200, json=releases or []))
    respx.get(f"{base}/issues").mock(return_value=httpx.Response(200, json=issues or []))


def issue(number: int, *, created_at: str, updated_at: str | None = None) -> dict[str, object]:
    return {
        "number": number,
        "title": f"Issue {number}",
        "html_url": f"https://github.com/octocat/hello-world/issues/{number}",
        "created_at": created_at,
        "updated_at": updated_at or created_at,
    }


def mock_repo_events(owner: str, repo: str, *, fail: bool = False) -> None:
    mock_repo(owner, repo)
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


def install_fake_publish(monkeypatch, *, accepted: bool = True) -> list[str]:
    published: list[str] = []

    async def fake_publish(event: GitHubEvent, _nsec: str, _relay_urls: list[str]) -> str | None:
        if not accepted:
            return None
        published.append(event.external_id)
        return "nostr-event-id"

    monkeypatch.setattr("nostr_dev.commands.github._publish_github_event", fake_publish)
    return published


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


@respx.mock
def test_github_sync_ignores_new_activity_on_old_issues(tmp_path: Path, monkeypatch) -> None:
    prepare_sync_db(tmp_path, monkeypatch, [("octocat", "hello-world")])
    published = install_fake_publish(monkeypatch)
    mock_repo("octocat", "hello-world")
    commented_on_today = issue(
        1, created_at="2013-01-01T00:00:00Z", updated_at="2026-07-12T10:00:00Z"
    )
    untouched_backlog = [issue(number, created_at="2014-01-01T00:00:00Z") for number in range(2, 9)]
    mock_repo_items("octocat", "hello-world", issues=[commented_on_today, *untouched_backlog])
    runner = CliRunner()

    first = runner.invoke(app, ["github", "sync"])
    second = runner.invoke(app, ["github", "sync"])

    assert "0 new events found, 0 published to Nostr" in first.stdout
    assert "0 new events found, 0 published to Nostr" in second.stdout
    assert published == []


@respx.mock
def test_github_sync_never_publishes_private_repos(tmp_path: Path, monkeypatch) -> None:
    prepare_sync_db(tmp_path, monkeypatch, [("octocat", "secret")])
    published = install_fake_publish(monkeypatch)
    mock_repo("octocat", "secret", private=True)
    mock_repo_items("octocat", "secret", issues=[issue(7, created_at="2026-07-12T10:00:00Z")])

    result = CliRunner().invoke(app, ["github", "sync"])

    assert "1 new events found, 0 published to Nostr" in result.stdout
    assert "octocat/secret" in result.stdout
    assert published == []


@respx.mock
def test_github_sync_skips_draft_releases(tmp_path: Path, monkeypatch) -> None:
    prepare_sync_db(tmp_path, monkeypatch, [("octocat", "hello-world")])
    published = install_fake_publish(monkeypatch)
    mock_repo("octocat", "hello-world")
    draft = {
        "id": 1,
        "tag_name": "v9.0.0",
        "name": "Unannounced",
        "draft": True,
        "html_url": "https://github.com/octocat/hello-world/releases/tag/untagged-1",
        "created_at": "2026-07-12T10:00:00Z",
        "published_at": None,
    }
    mock_repo_items("octocat", "hello-world", releases=[draft])

    result = CliRunner().invoke(app, ["github", "sync"])

    assert "0 new events found" in result.stdout
    assert published == []


@respx.mock
def test_github_sync_retries_notes_no_relay_accepted(tmp_path: Path, monkeypatch) -> None:
    prepare_sync_db(tmp_path, monkeypatch, [("octocat", "hello-world")])
    mock_repo("octocat", "hello-world")
    mock_repo_items("octocat", "hello-world", issues=[issue(5, created_at="2026-07-12T10:00:00Z")])
    runner = CliRunner()

    install_fake_publish(monkeypatch, accepted=False)
    relays_down = runner.invoke(app, ["github", "sync"])
    published = install_fake_publish(monkeypatch)
    relays_back = runner.invoke(app, ["github", "sync"])
    nothing_left = runner.invoke(app, ["github", "sync"])

    assert "1 new events found, 0 published to Nostr" in relays_down.stdout
    assert "next sync will retry" in relays_down.stdout
    assert "0 new events found, 1 published to Nostr" in relays_back.stdout
    assert "0 new events found, 0 published to Nostr" in nothing_left.stdout
    assert published == ["5"]


@respx.mock
def test_github_sync_limits_notes_per_repo(tmp_path: Path, monkeypatch) -> None:
    prepare_sync_db(tmp_path, monkeypatch, [("octocat", "hello-world")])
    monkeypatch.setenv("NOSTR_DEV_MAX_NOTES_PER_REPO", "2")
    published = install_fake_publish(monkeypatch)
    mock_repo("octocat", "hello-world")
    mock_repo_items(
        "octocat",
        "hello-world",
        issues=[issue(day, created_at=f"2026-07-{day}T10:00:00Z") for day in (14, 13, 12)],
    )
    runner = CliRunner()

    first = runner.invoke(app, ["github", "sync"])
    second = runner.invoke(app, ["github", "sync"])

    assert "3 new events found, 2 published to Nostr" in first.stdout
    assert "1 held back" in first.stdout
    assert "0 published to Nostr" in second.stdout
    assert published == ["13", "14"]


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
