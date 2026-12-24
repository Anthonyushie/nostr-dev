from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import pytest
import respx
from sqlmodel import Session, SQLModel
from typer.testing import CliRunner

from nostr_dev.cli import app
from nostr_dev.config import AppConfig
from nostr_dev.db import create_db_engine
from nostr_dev.models import WatchedRepo

API = "https://api.github.com"
PERIOD = ["--since", "2026-11-24", "--until", "2026-12-24"]


class TokenStore:
    def get(self, _key: str) -> str:
        return "ghp_valid"


@pytest.fixture(autouse=True)
def digest_home(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.delenv("NOSTR_DEV_DB_PATH", raising=False)
    monkeypatch.setattr("nostr_dev.commands.github.get_secret_store", TokenStore)


def watch(tmp_path: Path, *repos: tuple[str, str]) -> None:
    engine = create_db_engine(AppConfig(db_path=tmp_path / ".nostr-dev" / "db.sqlite"))
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        for owner, repo in repos:
            session.add(WatchedRepo(owner=owner, repo=repo))
        session.commit()
    engine.dispose()


def mock_repo(owner: str, repo: str, *, private: bool = False) -> None:
    respx.get(f"{API}/repos/{owner}/{repo}").mock(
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


def mock_activity(
    owner: str,
    repo: str,
    *,
    merged: int = 0,
    pulls: list[dict[str, object]] | None = None,
    releases: list[dict[str, object]] | None = None,
) -> respx.Route:
    pulls = pulls or []
    for pull in pulls:
        respx.get(f"{API}/repos/{owner}/{repo}/pulls/{pull['number']}").mock(
            return_value=httpx.Response(200, json=pull)
        )
    respx.get(f"{API}/repos/{owner}/{repo}/releases").mock(
        return_value=httpx.Response(200, json=releases or [])
    )
    # GitHub's search results count only the conversation, not the review comments.
    items = [{**pull, "review_comments": None} for pull in pulls]
    return respx.get(
        f"{API}/search/issues", params__contains={"q": search_query(owner, repo)}
    ).mock(
        return_value=httpx.Response(200, json={"total_count": merged or len(pulls), "items": items})
    )


def search_query(owner: str, repo: str) -> str:
    return f"repo:{owner}/{repo} is:pr is:merged merged:2026-11-24..2026-12-24"


def pull(number: int, title: str, comments: int, review_comments: int) -> dict[str, object]:
    return {
        "number": number,
        "title": title,
        "html_url": f"https://github.com/lightningnetwork/lnd/pull/{number}",
        "comments": comments,
        "review_comments": review_comments,
    }


@respx.mock
def test_digest_lists_the_most_discussed_pull_requests(tmp_path: Path) -> None:
    watch(tmp_path, ("lightningnetwork", "lnd"))
    mock_repo("lightningnetwork", "lnd")
    search = mock_activity(
        "lightningnetwork",
        "lnd",
        merged=155,
        pulls=[
            pull(11094, "[1/3] aux revocation: add deterministic HTLCs", 23, 89),
            pull(11529, "Remote signer: harden signing and stream lifecycle", 8, 166),
        ],
    )

    result = CliRunner().invoke(app, ["github", "digest", *PERIOD, "--limit", "2"])

    assert result.exit_code == 0
    assert "Top 2 of [155 merged]" in result.stdout
    assert "(#11529, 174 comments)" in result.stdout
    assert "(#11094, 112 comments)" in result.stdout
    assert result.stdout.index("#11529") < result.stdout.index("#11094")
    params = search.calls.last.request.url.params
    assert (params["sort"], params["order"], params["per_page"]) == ("comments", "desc", "2")


@respx.mock
def test_digest_lists_releases_from_the_period_only() -> None:
    def release(name: str, published_at: str | None, **extra: object) -> dict[str, object]:
        url = f"https://github.com/octocat/tool/releases/tag/{name}"
        return {
            "name": None,
            "tag_name": name,
            "html_url": url,
            "created_at": "2026-12-01T00:00:00Z",
            "published_at": published_at,
            **extra,
        }

    mock_repo("octocat", "tool")
    mock_activity(
        "octocat",
        "tool",
        releases=[
            release("after", "2026-12-25T00:00:00Z"),
            release("last-day", "2026-12-24T23:59:59Z"),
            release("draft", None, draft=True),
            release("first-day", "2026-11-24T00:00:00Z", prerelease=True),
            release("before", "2026-11-23T23:59:59Z"),
        ],
    )

    result = CliRunner().invoke(app, ["github", "digest", *PERIOD, "--repo", "octocat/tool"])

    listed = [line for line in result.stdout.splitlines() if line.startswith("- ")]
    assert listed == [
        "- [last-day](https://github.com/octocat/tool/releases/tag/last-day) "
        "(octocat/tool, 24 December 2026)",
        "- [first-day](https://github.com/octocat/tool/releases/tag/first-day) "
        "(octocat/tool, 24 November 2026, pre-release)",
    ]


@respx.mock
def test_digest_repo_option_replaces_the_watched_repos(tmp_path: Path) -> None:
    watch(tmp_path, ("octocat", "watched"))
    mock_repo("octocat", "other")
    mock_activity("octocat", "other", pulls=[pull(1, "Fix sync", 0, 0)])

    result = CliRunner().invoke(app, ["github", "digest", *PERIOD, "--repo", "octocat/other"])

    assert result.exit_code == 0
    assert "octocat/other" in result.stdout
    assert "octocat/watched" not in result.output


@respx.mock
def test_digest_leaves_out_private_and_quiet_repos(tmp_path: Path) -> None:
    watch(tmp_path, ("octocat", "quiet"), ("octocat", "secret"))
    mock_repo("octocat", "quiet")
    mock_activity("octocat", "quiet")
    mock_repo("octocat", "secret", private=True)

    result = CliRunner().invoke(app, ["github", "digest", *PERIOD])

    assert result.exit_code == 0
    assert result.stdout == ""
    assert "Nothing merged or released: octocat/quiet" in result.stderr
    assert "Private, left out: octocat/secret" in result.stderr


@respx.mock
def test_digest_reports_failed_repos_and_keeps_the_rest(tmp_path: Path) -> None:
    watch(tmp_path, ("octocat", "broken"), ("octocat", "tool"))
    respx.get(f"{API}/repos/octocat/broken").mock(return_value=httpx.Response(500))
    mock_repo("octocat", "tool")
    mock_activity("octocat", "tool", pulls=[pull(1, "Fix sync", 0, 0)])
    runner = CliRunner()

    partial = runner.invoke(app, ["github", "digest", *PERIOD])
    nothing_read = runner.invoke(app, ["github", "digest", *PERIOD, "--repo", "octocat/broken"])

    assert partial.exit_code == 0
    assert "Fix sync" in partial.stdout
    assert "octocat/broken" not in partial.stdout
    assert "HTTP 500" in partial.stderr
    assert nothing_read.exit_code == 1


@respx.mock
@pytest.mark.parametrize(
    "search_response",
    [
        {"total_count": 9, "incomplete_results": True, "items": []},
        {"total_count": 1, "items": [{"title": "no number"}]},
        {"items": []},
    ],
)
def test_digest_reports_a_search_it_cannot_trust(search_response: dict[str, object]) -> None:
    mock_repo("octocat", "tool")
    respx.get(f"{API}/search/issues").mock(return_value=httpx.Response(200, json=search_response))

    result = CliRunner().invoke(app, ["github", "digest", *PERIOD, "--repo", "octocat/tool"])

    assert result.exit_code == 1
    assert result.stdout == ""
    assert "- octocat/tool: GitHub" in result.stderr


@respx.mock
def test_digest_writes_a_new_file_but_never_replaces_one(tmp_path: Path) -> None:
    mock_repo("octocat", "tool")
    mock_activity("octocat", "tool", pulls=[pull(1, "Blocks → headers", 0, 0)])
    agenda = tmp_path / "agenda.md"
    command = ["github", "digest", *PERIOD, "--repo", "octocat/tool", "--output", str(agenda)]
    runner = CliRunner()

    first = runner.invoke(app, command)
    agenda.write_text("edited by hand", encoding="utf-8")
    second = runner.invoke(app, command)

    assert first.exit_code == 0
    assert first.stdout == ""
    assert "agenda.md" in first.stderr.replace("\n", "")
    assert second.exit_code == 1
    assert "already exists" in " ".join(second.stderr.split())
    assert agenda.read_text(encoding="utf-8") == "edited by hand"


@respx.mock
def test_digest_output_survives_a_legacy_encoding() -> None:
    mock_repo("octocat", "tool")
    mock_activity("octocat", "tool", pulls=[pull(1, "Blocks → headers", 0, 0)])

    result = CliRunner(charset="cp1252").invoke(
        app, ["github", "digest", *PERIOD, "--repo", "octocat/tool"]
    )

    assert result.exit_code == 0
    assert "Blocks → headers" in result.stdout_bytes.decode("utf-8")


@respx.mock
def test_digest_covers_the_last_30_days_by_default() -> None:
    mock_repo("octocat", "tool")
    respx.get(f"{API}/repos/octocat/tool/releases").mock(return_value=httpx.Response(200, json=[]))
    search = respx.get(f"{API}/search/issues").mock(
        return_value=httpx.Response(200, json={"total_count": 0, "items": []})
    )
    today = datetime.now(UTC).date()

    CliRunner().invoke(app, ["github", "digest", "--repo", "octocat/tool"])

    period = search.calls.last.request.url.params["q"].rsplit("merged:", 1)[1]
    start, end = (date.fromisoformat(day) for day in period.split(".."))
    assert end - start == timedelta(days=30)
    assert end - today <= timedelta(days=1)


def test_digest_rejects_a_backwards_period() -> None:
    result = CliRunner().invoke(
        app, ["github", "digest", "--since", "2026-12-24", "--until", "2026-11-24"]
    )

    assert result.exit_code == 1
    assert "--since must not be later" in result.stderr


def test_digest_without_repos_explains_what_to_do() -> None:
    result = CliRunner().invoke(app, ["github", "digest"])

    assert result.exit_code == 1
    assert "github watch" in result.stderr
    assert "--repo" in result.stderr
