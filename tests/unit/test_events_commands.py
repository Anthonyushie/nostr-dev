from pathlib import Path

from sqlmodel import Session, SQLModel
from typer.testing import CliRunner

from nostr_dev.cli import app
from nostr_dev.config import AppConfig
from nostr_dev.db import create_db_engine
from nostr_dev.models import Relay
from nostr_dev.services.nostr import build_text_note_event, generate_keypair


def prepare_events_db(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.delenv("NOSTR_DEV_DB_PATH", raising=False)
    engine = create_db_engine(AppConfig(db_path=tmp_path / ".nostr-dev" / "db.sqlite"))
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(Relay(url="wss://relay-one.example"))
        session.add(Relay(url="wss://relay-two.example"))
        session.commit()


def test_events_passes_author_kind_limit_filters(tmp_path: Path, monkeypatch) -> None:
    prepare_events_db(tmp_path, monkeypatch)
    keypair = generate_keypair()
    captured: dict[str, object] = {}
    event = build_text_note_event("hello from relay", [], keypair.nsec)

    async def fake_subscribe_events(
        subscription_filter: object,
        relay_urls: list[str],
        timeout_seconds: float,
    ) -> list[object]:
        captured["filter_json"] = subscription_filter.as_json()
        captured["relay_urls"] = relay_urls
        captured["timeout_seconds"] = timeout_seconds
        return [event]

    monkeypatch.setattr("nostr_dev.commands.events._subscribe_events", fake_subscribe_events)

    result = CliRunner().invoke(
        app,
        ["events", "--author", keypair.npub, "--kind", "1", "--limit", "7", "--timeout", "2"],
    )

    assert result.exit_code == 0
    assert "hello from relay" in result.stdout
    assert '"authors"' in str(captured["filter_json"])
    assert '"kinds":[1]' in str(captured["filter_json"])
    assert '"limit":7' in str(captured["filter_json"])
    assert captured["relay_urls"] == ["wss://relay-one.example", "wss://relay-two.example"]
    assert captured["timeout_seconds"] == 2.0


def test_events_requires_active_relays(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.delenv("NOSTR_DEV_DB_PATH", raising=False)

    result = CliRunner().invoke(app, ["events"])

    assert result.exit_code == 1
    assert "relay add" in result.stderr


def test_events_formats_empty_results(tmp_path: Path, monkeypatch) -> None:
    prepare_events_db(tmp_path, monkeypatch)

    async def fake_subscribe_events(
        _subscription_filter: object,
        _relay_urls: list[str],
        _timeout_seconds: float,
    ) -> list[object]:
        return []

    monkeypatch.setattr("nostr_dev.commands.events._subscribe_events", fake_subscribe_events)

    result = CliRunner().invoke(app, ["events"])

    assert result.exit_code == 0
    assert "Nostr Events" in result.stdout
