"""Run the CLI against a real local relay, with nothing in the Nostr path mocked."""

import asyncio
from collections.abc import Iterator
from pathlib import Path

import pytest
from nostr_sdk import LocalRelay
from typer.testing import CliRunner

from nostr_dev.cli import app
from nostr_dev.secrets import SecretStore


class MemorySecretStore(SecretStore):
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def get(self, key: str) -> str | None:
        return self.values.get(key)

    def set(self, key: str, value: str) -> None:
        self.values[key] = value

    def delete(self, key: str) -> None:
        self.values.pop(key, None)


@pytest.fixture
def local_relay_url() -> Iterator[str]:
    async def start(relay: LocalRelay) -> str:
        await relay.run()
        return str(await relay.url())

    relay = LocalRelay()
    yield asyncio.run(start(relay))
    relay.shutdown()


@pytest.mark.parametrize(
    ("note", "shown"),
    [
        ("hello from the test suite", "hello from the test suite"),
        ("[acme/widget] unbalanced [/b] brackets", "[acme/widget] unbalanced [/b] brackets"),
        ("escape \x1b]52;c;cm0=\x1b\\codes", "escape ]52;c;cm0=\\codes"),
    ],
)
def test_publish_then_read_back(
    note: str, shown: str, local_relay_url: str, tmp_path: Path, monkeypatch
) -> None:
    store = MemorySecretStore()
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr("nostr_dev.commands.keys.get_secret_store", lambda: store)
    monkeypatch.setattr("nostr_dev.commands.publish.get_secret_store", lambda: store)
    runner = CliRunner()

    for command in (["keygen"], ["relay", "add", local_relay_url.rstrip("/")]):
        assert runner.invoke(app, command).exit_code == 0
    published = runner.invoke(app, ["publish", note])
    events = runner.invoke(app, ["events", "--kind", "1"], env={"COLUMNS": "200"})

    assert published.exit_code == 0
    assert "1/1 relays confirmed" in published.stdout
    assert events.exit_code == 0
    assert shown in events.stdout
