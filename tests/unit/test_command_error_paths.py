from pathlib import Path

from sqlmodel import Session, SQLModel
from typer.testing import CliRunner

from nostr_dev.cli import app
from nostr_dev.config import AppConfig
from nostr_dev.db import create_db_engine
from nostr_dev.models import Key


def test_relay_add_rejects_malformed_url(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)

    result = CliRunner().invoke(app, ["relay", "add", "http://relay.example"])

    assert result.exit_code == 1
    assert "wss:// URL" in result.stderr
    assert "Traceback" not in result.stderr


def test_publish_without_key_reports_keygen_hint(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)

    result = CliRunner().invoke(app, ["publish", "hello"])

    assert result.exit_code == 1
    assert "nostr-dev keygen" in result.stderr
    assert "Traceback" not in result.stderr


def test_publish_without_relays_reports_relay_add_hint(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    engine = create_db_engine(AppConfig(db_path=tmp_path / ".nostr-dev" / "db.sqlite"))
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(Key(npub="npub1active"))
        session.commit()
    engine.dispose()

    publish_result = CliRunner().invoke(app, ["publish", "hello"])

    assert publish_result.exit_code == 1
    assert "relay add" in publish_result.stderr
    assert "Traceback" not in publish_result.stderr
