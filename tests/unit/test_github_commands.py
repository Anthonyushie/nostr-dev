from pathlib import Path

import httpx
import respx
from typer.testing import CliRunner

from nostr_dev.cli import app
from nostr_dev.secrets import SecretStore


class FakeSecretStore(SecretStore):
    def __init__(self, initial: dict[str, str] | None = None) -> None:
        self.values = initial or {}

    def get(self, key: str) -> str | None:
        return self.values.get(key)

    def set(self, key: str, value: str) -> None:
        self.values[key] = value

    def delete(self, key: str) -> None:
        self.values.pop(key, None)


def prepare_github_command(tmp_path: Path, monkeypatch, store: FakeSecretStore) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.delenv("NOSTR_DEV_DB_PATH", raising=False)
    monkeypatch.setattr("nostr_dev.commands.github.get_secret_store", lambda: store)


@respx.mock
def test_github_login_with_valid_env_token(tmp_path: Path, monkeypatch) -> None:
    store = FakeSecretStore()
    prepare_github_command(tmp_path, monkeypatch, store)
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_valid")
    respx.get("https://api.github.com/user").mock(
        return_value=httpx.Response(
            200,
            json={"login": "octocat"},
            headers={"X-OAuth-Scopes": "repo"},
        )
    )

    result = CliRunner().invoke(app, ["github", "login"])

    assert result.exit_code == 0
    assert "Authenticated as octocat" in result.stdout
    assert store.values["github_token"] == "ghp_valid"


@respx.mock
def test_github_login_invalid_token(tmp_path: Path, monkeypatch) -> None:
    store = FakeSecretStore()
    prepare_github_command(tmp_path, monkeypatch, store)
    monkeypatch.setenv("GITHUB_TOKEN", "bad-token")
    respx.get("https://api.github.com/user").mock(return_value=httpx.Response(401))

    result = CliRunner().invoke(app, ["github", "login"])

    assert result.exit_code == 1
    assert "invalid or expired" in result.stderr
    assert store.values == {}


@respx.mock
def test_github_login_insufficient_scopes(tmp_path: Path, monkeypatch) -> None:
    store = FakeSecretStore()
    prepare_github_command(tmp_path, monkeypatch, store)
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_no_repo")
    respx.get("https://api.github.com/user").mock(
        return_value=httpx.Response(
            200,
            json={"login": "octocat"},
            headers={"X-OAuth-Scopes": "read:user"},
        )
    )

    result = CliRunner().invoke(app, ["github", "login"])

    assert result.exit_code == 1
    assert "missing required repository access scope" in result.stderr
    assert store.values == {}


@respx.mock
def test_github_watch_repo(tmp_path: Path, monkeypatch) -> None:
    store = FakeSecretStore({"github_token": "ghp_valid"})
    prepare_github_command(tmp_path, monkeypatch, store)
    respx.get("https://api.github.com/repos/octocat/hello-world").mock(
        return_value=httpx.Response(
            200,
            json={
                "name": "hello-world",
                "full_name": "octocat/hello-world",
                "html_url": "https://github.com/octocat/hello-world",
                "owner": {"login": "octocat"},
            },
        )
    )

    result = CliRunner().invoke(app, ["github", "watch", "octocat/hello-world"])
    list_result = CliRunner().invoke(app, ["github", "list"])

    assert result.exit_code == 0
    assert "Watching octocat/hello-world" in result.stdout
    assert "octocat/hello-world" in list_result.stdout


@respx.mock
def test_github_watch_explains_private_repos(tmp_path: Path, monkeypatch) -> None:
    store = FakeSecretStore({"github_token": "ghp_valid"})
    prepare_github_command(tmp_path, monkeypatch, store)
    respx.get("https://api.github.com/repos/octocat/secret").mock(
        return_value=httpx.Response(
            200,
            json={
                "name": "secret",
                "full_name": "octocat/secret",
                "html_url": "https://github.com/octocat/secret",
                "owner": {"login": "octocat"},
                "private": True,
            },
        )
    )

    result = CliRunner().invoke(app, ["github", "watch", "octocat/secret"])

    assert result.exit_code == 0
    assert "Watching octocat/secret" in result.stdout
    assert "never published" in result.stdout


@respx.mock
def test_github_watch_missing_repo(tmp_path: Path, monkeypatch) -> None:
    store = FakeSecretStore({"github_token": "ghp_valid"})
    prepare_github_command(tmp_path, monkeypatch, store)
    respx.get("https://api.github.com/repos/octocat/missing").mock(return_value=httpx.Response(404))

    result = CliRunner().invoke(app, ["github", "watch", "octocat/missing"])

    assert result.exit_code == 1
    assert "not found" in result.stderr


@respx.mock
def test_github_watch_duplicate_repo(tmp_path: Path, monkeypatch) -> None:
    store = FakeSecretStore({"github_token": "ghp_valid"})
    prepare_github_command(tmp_path, monkeypatch, store)
    respx.get("https://api.github.com/repos/octocat/hello-world").mock(
        return_value=httpx.Response(
            200,
            json={
                "name": "hello-world",
                "full_name": "octocat/hello-world",
                "html_url": "https://github.com/octocat/hello-world",
                "owner": {"login": "octocat"},
            },
        )
    )
    runner = CliRunner()

    first = runner.invoke(app, ["github", "watch", "octocat/hello-world"])
    duplicate = runner.invoke(app, ["github", "watch", "octocat/hello-world"])

    assert first.exit_code == 0
    assert duplicate.exit_code == 1
    assert "Already watching" in duplicate.stderr
