from datetime import UTC, datetime
from pathlib import Path

import httpx
import respx
from sqlmodel import Session, SQLModel
from typer.testing import CliRunner

from nostr_dev.cli import app
from nostr_dev.config import AppConfig
from nostr_dev.db import create_db_engine
from nostr_dev.models import WatchedRepo
from nostr_dev.secrets import SecretStore


class FakeSecretStore(SecretStore):
    def __init__(self, values: dict[str, str]) -> None:
        self.values = values

    def get(self, key: str) -> str | None:
        return self.values.get(key)

    def set(self, key: str, value: str) -> None:
        self.values[key] = value

    def delete(self, key: str) -> None:
        self.values.pop(key, None)


def prepare_opportunities_db(
    tmp_path: Path,
    monkeypatch,
    repos: list[tuple[str, str]],
) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.delenv("NOSTR_DEV_DB_PATH", raising=False)
    monkeypatch.setattr(
        "nostr_dev.commands.github.get_secret_store",
        lambda: FakeSecretStore({"github_token": "ghp_valid"}),
    )
    engine = create_db_engine(AppConfig(db_path=tmp_path / ".nostr-dev" / "db.sqlite"))
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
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


def issue_item(owner: str, repo: str, number: int, title: str, label: str) -> dict[str, object]:
    return {
        "number": number,
        "title": title,
        "html_url": f"https://github.com/{owner}/{repo}/issues/{number}",
        "labels": [{"name": label}],
    }


def mock_issue_search(
    responses_by_query_part: dict[str, list[dict[str, object]]],
) -> list[str]:
    queries: list[str] = []

    def responder(request: httpx.Request) -> httpx.Response:
        query = request.url.params["q"]
        queries.append(query)
        for query_part, items in responses_by_query_part.items():
            if query_part in query:
                return httpx.Response(200, json={"items": items})
        return httpx.Response(200, json={"items": []})

    respx.get("https://api.github.com/search/issues").mock(side_effect=responder)
    return queries


@respx.mock
def test_github_opportunities_filters_by_custom_label(tmp_path: Path, monkeypatch) -> None:
    prepare_opportunities_db(tmp_path, monkeypatch, [("octocat", "hello-world")])
    queries = mock_issue_search(
        {
            'repo:octocat/hello-world is:issue is:open label:"bounty"': [
                issue_item("octocat", "hello-world", 7, "Add relay discovery", "bounty")
            ]
        }
    )

    result = CliRunner().invoke(app, ["github", "opportunities", "--label", "bounty"])

    assert result.exit_code == 0
    assert queries == ['repo:octocat/hello-world is:issue is:open label:"bounty"']
    assert "good first issue" not in " ".join(queries)
    assert "octocat/hello-world" in result.stdout
    assert "#7" in result.stdout
    assert "Add relay discovery" in result.stdout
    assert "bounty" in result.stdout


@respx.mock
def test_github_opportunities_groups_by_repo(tmp_path: Path, monkeypatch) -> None:
    prepare_opportunities_db(
        tmp_path,
        monkeypatch,
        [("octocat", "hello-world"), ("rust-nostr", "nostr")],
    )
    mock_issue_search(
        {
            'repo:octocat/hello-world is:issue is:open label:"good first issue"': [
                issue_item("octocat", "hello-world", 1, "Polish CLI output", "good first issue")
            ],
            'repo:rust-nostr/nostr is:issue is:open label:"good first issue"': [
                issue_item("rust-nostr", "nostr", 2, "Improve SDK example", "good first issue")
            ],
        }
    )

    result = CliRunner().invoke(app, ["github", "opportunities"])

    assert result.exit_code == 0
    assert "GitHub Opportunities: octocat/hello-world" in result.stdout
    assert "GitHub Opportunities: rust-nostr/nostr" in result.stdout
    assert result.stdout.index("octocat/hello-world") < result.stdout.index("rust-nostr/nostr")
    assert "Polish CLI output" in result.stdout
    assert "Improve SDK example" in result.stdout


@respx.mock
def test_github_opportunities_repo_scoping(tmp_path: Path, monkeypatch) -> None:
    prepare_opportunities_db(
        tmp_path,
        monkeypatch,
        [("octocat", "hello-world"), ("rust-nostr", "nostr")],
    )
    queries = mock_issue_search(
        {
            'repo:rust-nostr/nostr is:issue is:open label:"good first issue"': [
                issue_item("rust-nostr", "nostr", 3, "Tighten relay docs", "good first issue")
            ]
        }
    )

    result = CliRunner().invoke(
        app,
        ["github", "opportunities", "--repo", "rust-nostr/nostr", "--label", "good first issue"],
    )

    assert result.exit_code == 0
    assert queries == ['repo:rust-nostr/nostr is:issue is:open label:"good first issue"']
    assert "rust-nostr/nostr" in result.stdout
    assert "Tighten relay docs" in result.stdout
    assert "octocat/hello-world" not in result.stdout


@respx.mock
def test_github_opportunities_empty_results_message(tmp_path: Path, monkeypatch) -> None:
    prepare_opportunities_db(tmp_path, monkeypatch, [("octocat", "hello-world")])
    mock_issue_search({})

    result = CliRunner().invoke(app, ["github", "opportunities"])

    assert result.exit_code == 0
    assert "No opportunities found" in result.stdout
    assert "GitHub Opportunities:" not in result.stdout
