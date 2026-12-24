from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

from typer.testing import CliRunner

from nostr_dev.cli import app
from nostr_dev.exceptions import SecretStoreError
from nostr_dev.models import Key
from nostr_dev.secrets import SecretStore
from nostr_dev.services.nostr import NostrKeyPair, generate_keypair


class FakeExecResult:
    def __init__(self, keys: list[Key]) -> None:
        self.keys = sorted(keys, key=lambda key: (key.created_at, key.id or 0), reverse=True)

    def all(self) -> list[Key]:
        return self.keys

    def first(self) -> Key | None:
        return self.keys[0] if self.keys else None


class FakeSession:
    def __init__(self, keys: list[Key] | None = None) -> None:
        self.keys = keys or []
        self.commits = 0
        self.rollbacks = 0
        self.deleted: list[Key] = []

    def exec(self, _statement: object) -> FakeExecResult:
        return FakeExecResult(self.keys)

    def add(self, key: Key) -> None:
        key.id = len(self.keys) + 1
        self.keys.append(key)

    def delete(self, key: Key) -> None:
        self.deleted.append(key)
        self.keys.remove(key)

    def flush(self) -> None:
        return None

    def commit(self) -> None:
        self.commits += 1

    def refresh(self, _key: Key) -> None:
        return None

    def rollback(self) -> None:
        self.rollbacks += 1


class FakeSecretStore(SecretStore):
    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.deleted: list[str] = []

    def get(self, key: str) -> str | None:
        return self.values.get(key)

    def set(self, key: str, value: str) -> None:
        self.values[key] = value

    def delete(self, key: str) -> None:
        self.deleted.append(key)
        self.values.pop(key, None)


def install_fakes(monkeypatch, session: FakeSession, store: FakeSecretStore) -> None:
    @contextmanager
    def managed_session() -> Iterator[FakeSession]:
        yield session

    monkeypatch.setattr("nostr_dev.commands.keys._managed_session", managed_session)
    monkeypatch.setattr("nostr_dev.commands.keys.get_secret_store", lambda: store)


def test_keygen_success(monkeypatch) -> None:
    session = FakeSession()
    store = FakeSecretStore()
    keypair = NostrKeyPair(npub="npub1generated", nsec="nsec1generated")
    install_fakes(monkeypatch, session, store)
    monkeypatch.setattr("nostr_dev.commands.keys.generate_keypair", lambda: keypair)

    result = CliRunner().invoke(app, ["keygen"])

    assert result.exit_code == 0
    assert "npub1generated" in result.stdout
    assert "nsec1generated" not in result.stdout
    assert [key.npub for key in session.keys] == ["npub1generated"]
    assert store.values == {"npub1generated": "nsec1generated"}


def test_import_valid_nsec(monkeypatch) -> None:
    session = FakeSession()
    store = FakeSecretStore()
    keypair = generate_keypair()
    install_fakes(monkeypatch, session, store)

    result = CliRunner().invoke(app, ["import", keypair.nsec])

    assert result.exit_code == 0
    assert keypair.npub in result.stdout
    assert [key.npub for key in session.keys] == [keypair.npub]
    assert store.values == {keypair.npub: keypair.nsec}


def test_import_valid_nsec_from_stdin(monkeypatch) -> None:
    session = FakeSession()
    store = FakeSecretStore()
    keypair = generate_keypair()
    install_fakes(monkeypatch, session, store)

    result = CliRunner().invoke(app, ["import"], input=f"{keypair.nsec}\n")

    assert result.exit_code == 0
    assert keypair.npub in result.stdout
    assert [key.npub for key in session.keys] == [keypair.npub]
    assert store.values == {keypair.npub: keypair.nsec}


def test_import_invalid_nsec_leaves_no_partial_state(monkeypatch) -> None:
    session = FakeSession()
    store = FakeSecretStore()
    install_fakes(monkeypatch, session, store)

    result = CliRunner().invoke(app, ["import", "not-an-nsec"])

    assert result.exit_code == 1
    assert "Invalid Nostr secret key" in result.stderr
    assert session.keys == []
    assert store.values == {}


def test_whoami_with_existing_key(monkeypatch) -> None:
    older_key = Key(
        id=1,
        npub="npub1older",
        created_at=datetime.now(UTC) - timedelta(days=1),
    )
    newer_key = Key(id=2, npub="npub1newer", created_at=datetime.now(UTC))
    session = FakeSession([older_key, newer_key])
    store = FakeSecretStore()
    install_fakes(monkeypatch, session, store)

    result = CliRunner().invoke(app, ["whoami"])

    assert result.exit_code == 0
    assert "npub1newer" in result.stdout
    assert "npub1older" not in result.stdout


def test_whoami_without_existing_key(monkeypatch) -> None:
    session = FakeSession()
    store = FakeSecretStore()
    install_fakes(monkeypatch, session, store)

    result = CliRunner().invoke(app, ["whoami"])

    assert result.exit_code == 0
    assert "No keys found" in result.stdout
    assert "nostr-dev keygen" in result.stdout


def test_keygen_refuses_existing_key_without_force(monkeypatch) -> None:
    existing_key = Key(id=1, npub="npub1existing", created_at=datetime.now(UTC))
    session = FakeSession([existing_key])
    store = FakeSecretStore()
    keypair = NostrKeyPair(npub="npub1generated", nsec="nsec1generated")
    install_fakes(monkeypatch, session, store)
    monkeypatch.setattr("nostr_dev.commands.keys.generate_keypair", lambda: keypair)

    result = CliRunner().invoke(app, ["keygen"])

    assert result.exit_code == 1
    assert "--force" in result.stderr
    assert [key.npub for key in session.keys] == ["npub1existing"]
    assert store.values == {}


def test_keygen_force_replaces_existing_key(monkeypatch) -> None:
    existing_key = Key(id=1, npub="npub1existing", created_at=datetime.now(UTC))
    session = FakeSession([existing_key])
    store = FakeSecretStore()
    store.values["npub1existing"] = "nsec1existing"
    keypair = NostrKeyPair(npub="npub1generated", nsec="nsec1generated")
    install_fakes(monkeypatch, session, store)
    monkeypatch.setattr("nostr_dev.commands.keys.generate_keypair", lambda: keypair)

    result = CliRunner().invoke(app, ["keygen", "--force"])

    assert result.exit_code == 0
    assert store.deleted == ["npub1existing"]
    assert [key.npub for key in session.keys] == ["npub1generated"]
    assert store.values == {"npub1generated": "nsec1generated"}


def test_failed_force_replacement_keeps_the_existing_key(monkeypatch) -> None:
    class LockedSecretStore(FakeSecretStore):
        def set(self, key: str, value: str) -> None:
            raise SecretStoreError("Could not write to the operating system keychain.")

    existing_key = Key(id=1, npub="npub1existing", created_at=datetime.now(UTC))
    session = FakeSession([existing_key])
    store = LockedSecretStore()
    store.values["npub1existing"] = "nsec1existing"
    install_fakes(monkeypatch, session, store)

    result = CliRunner().invoke(app, ["keygen", "--force"])

    assert result.exit_code == 1
    assert [key.npub for key in session.keys] == ["npub1existing"]
    assert store.values == {"npub1existing": "nsec1existing"}


def test_force_import_of_the_current_key_keeps_its_secret(monkeypatch) -> None:
    keypair = generate_keypair()
    session = FakeSession([Key(id=1, npub=keypair.npub, created_at=datetime.now(UTC))])
    store = FakeSecretStore()
    store.values[keypair.npub] = keypair.nsec
    install_fakes(monkeypatch, session, store)

    result = CliRunner().invoke(app, ["import", keypair.nsec, "--force"])

    assert result.exit_code == 0
    assert [key.npub for key in session.keys] == [keypair.npub]
    assert store.values == {keypair.npub: keypair.nsec}
