from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from sqlmodel import Session, SQLModel
from typer.testing import CliRunner

from nostr_dev.cli import app
from nostr_dev.config import AppConfig
from nostr_dev.db import create_db_engine
from nostr_dev.models import Key, Relay
from nostr_dev.secrets import SecretStore
from nostr_dev.services.relay import PublishResult, PublishStatus


class FakeEventId:
    def to_hex(self) -> str:
        return "event123"


class FakeEvent:
    def id(self) -> FakeEventId:
        return FakeEventId()


class FakeSecretStore(SecretStore):
    def get(self, key: str) -> str | None:
        return "nsec1fake" if key == "npub1active" else None

    def set(self, key: str, value: str) -> None:
        return None

    def delete(self, key: str) -> None:
        return None


def prepare_publish_db(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.delenv("NOSTR_DEV_DB_PATH", raising=False)
    engine = create_db_engine(AppConfig(db_path=tmp_path / ".nostr-dev" / "db.sqlite"))
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(Key(npub="npub1active", created_at=datetime.now(UTC)))
        session.add(Relay(url="wss://relay-one.example"))
        session.add(Relay(url="wss://relay-two.example"))
        session.commit()


def install_publish_fakes(
    monkeypatch,
    result_factory: Callable[[list[str]], list[PublishResult]],
) -> None:
    async def fake_publish_event(
        _event: object,
        relay_urls: list[str],
        _timeout_seconds: float,
    ) -> list[PublishResult]:
        return result_factory(relay_urls)

    monkeypatch.setattr("nostr_dev.commands.publish.get_secret_store", lambda: FakeSecretStore())
    monkeypatch.setattr(
        "nostr_dev.commands.publish.build_text_note_event",
        lambda *_args: FakeEvent(),
    )
    monkeypatch.setattr("nostr_dev.commands.publish._publish_event", fake_publish_event)


def test_publish_all_accept(tmp_path: Path, monkeypatch) -> None:
    prepare_publish_db(tmp_path, monkeypatch)
    install_publish_fakes(
        monkeypatch,
        lambda urls: [PublishResult(url=url, status=PublishStatus.ACCEPTED) for url in urls],
    )

    result = CliRunner().invoke(app, ["publish", "hello"])

    assert result.exit_code == 0
    assert "Event ID: event123" in result.stdout
    assert "2/2 relays confirmed" in result.stdout
    assert "accepted" in result.stdout


def test_publish_partial_accept(tmp_path: Path, monkeypatch) -> None:
    prepare_publish_db(tmp_path, monkeypatch)
    install_publish_fakes(
        monkeypatch,
        lambda urls: [
            PublishResult(url=urls[0], status=PublishStatus.ACCEPTED),
            PublishResult(url=urls[1], status=PublishStatus.REJECTED, reason="blocked"),
        ],
    )

    result = CliRunner().invoke(app, ["publish", "hello"])

    assert result.exit_code == 0
    assert "1/2 relays confirmed" in result.stdout
    assert "blocked" in result.stdout


def test_publish_all_reject(tmp_path: Path, monkeypatch) -> None:
    prepare_publish_db(tmp_path, monkeypatch)
    install_publish_fakes(
        monkeypatch,
        lambda urls: [
            PublishResult(url=url, status=PublishStatus.REJECTED, reason="invalid") for url in urls
        ],
    )

    result = CliRunner().invoke(app, ["publish", "hello"])

    assert result.exit_code == 1
    assert "0/2 relays confirmed" in result.stdout
    assert "invalid" in result.stdout


def test_publish_all_timeout(tmp_path: Path, monkeypatch) -> None:
    prepare_publish_db(tmp_path, monkeypatch)
    install_publish_fakes(
        monkeypatch,
        lambda urls: [
            PublishResult(url=url, status=PublishStatus.TIMEOUT, reason="timed out") for url in urls
        ],
    )

    result = CliRunner().invoke(app, ["publish", "hello"])

    assert result.exit_code == 1
    assert "0/2 relays confirmed" in result.stdout
    assert "timed out" in result.stdout
