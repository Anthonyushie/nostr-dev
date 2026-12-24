from pathlib import Path

import pytest
from typer.testing import CliRunner

from nostr_dev.cli import app
from nostr_dev.services.relay import PingResult, PingStatus


def prepare_temp_home(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.delenv("NOSTR_DEV_DB_PATH", raising=False)


def test_relay_add_rejects_duplicate_cleanly(tmp_path: Path, monkeypatch) -> None:
    prepare_temp_home(tmp_path, monkeypatch)
    runner = CliRunner()

    first = runner.invoke(app, ["relay", "add", "wss://relay.example"])
    duplicate = runner.invoke(app, ["relay", "add", "wss://relay.example"])

    assert first.exit_code == 0
    assert duplicate.exit_code == 1
    assert "Relay already exists" in duplicate.stderr
    assert "Traceback" not in duplicate.stderr


@pytest.mark.parametrize("url", ["ws://127.0.0.1:7777", "ws://localhost:7777", "ws://[::1]:7777"])
def test_relay_add_accepts_local_ws_relays(url: str, tmp_path: Path, monkeypatch) -> None:
    prepare_temp_home(tmp_path, monkeypatch)

    result = CliRunner().invoke(app, ["relay", "add", url])

    assert result.exit_code == 0
    assert url in result.stdout


@pytest.mark.parametrize("url", ["ws://relay.example", "ws://localhost.example", "wss://", "ws://"])
def test_relay_add_rejects_insecure_or_incomplete_urls(
    url: str, tmp_path: Path, monkeypatch
) -> None:
    prepare_temp_home(tmp_path, monkeypatch)

    result = CliRunner().invoke(app, ["relay", "add", url])

    assert result.exit_code == 1
    assert "wss:// URL" in result.stderr


def test_relay_list_empty_table_does_not_error(tmp_path: Path, monkeypatch) -> None:
    prepare_temp_home(tmp_path, monkeypatch)

    result = CliRunner().invoke(app, ["relay", "list"])

    assert result.exit_code == 0
    assert "Relays" in result.stdout


def test_relay_ping_updates_db_and_prints_table(tmp_path: Path, monkeypatch) -> None:
    prepare_temp_home(tmp_path, monkeypatch)

    async def fake_ping_urls(urls: list[str], _timeout_seconds: float) -> list[PingResult]:
        return [PingResult(url=url, status=PingStatus.ONLINE, latency_ms=42) for url in urls]

    monkeypatch.setattr("nostr_dev.commands.relay._ping_urls", fake_ping_urls)
    runner = CliRunner()

    add_result = runner.invoke(app, ["relay", "add", "wss://relay.example"])
    ping_result = runner.invoke(app, ["relay", "ping"])
    list_result = runner.invoke(app, ["relay", "list"])

    assert add_result.exit_code == 0
    assert ping_result.exit_code == 0
    assert "Relay Ping" in ping_result.stdout
    assert "Online" in ping_result.stdout
    assert "42 ms" in list_result.stdout


def test_relay_remove_confirms_before_deleting(tmp_path: Path, monkeypatch) -> None:
    prepare_temp_home(tmp_path, monkeypatch)
    runner = CliRunner()

    add_result = runner.invoke(app, ["relay", "add", "wss://relay.example"])
    remove_result = runner.invoke(app, ["relay", "remove", "wss://relay.example"], input="y\n")
    list_result = runner.invoke(app, ["relay", "list"])

    assert add_result.exit_code == 0
    assert remove_result.exit_code == 0
    assert "Removed relay" in remove_result.stdout
    assert "wss://relay.example" not in list_result.stdout
