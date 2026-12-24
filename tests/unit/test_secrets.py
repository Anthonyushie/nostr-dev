from pathlib import Path

from nostr_dev.config import AppConfig
from nostr_dev.secrets import EncryptedFileSecretStore, get_secret_store


class UnavailableKeyring:
    priority = 0


def test_encrypted_file_secret_store_round_trip(tmp_path: Path) -> None:
    secrets_path = tmp_path / "secrets.enc"
    store = EncryptedFileSecretStore(
        path=secrets_path,
        passphrase_provider=lambda: "correct horse battery staple",
    )

    assert store.get("github-token") is None

    store.set("github-token", "ghp_secret")
    assert store.get("github-token") == "ghp_secret"

    reopened = EncryptedFileSecretStore(
        path=secrets_path,
        passphrase_provider=lambda: "correct horse battery staple",
    )
    assert reopened.get("github-token") == "ghp_secret"

    reopened.delete("github-token")
    assert reopened.get("github-token") is None


def test_secret_store_factory_falls_back_when_keyring_unavailable(
    tmp_path: Path,
    monkeypatch,
    capsys,
) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr("nostr_dev.secrets.keyring.get_keyring", lambda: UnavailableKeyring())
    monkeypatch.setattr("nostr_dev.secrets.getpass.getpass", lambda _prompt: "passphrase")

    store = get_secret_store(AppConfig(secret_backend=None))

    assert isinstance(store, EncryptedFileSecretStore)
    store.set("api-token", "token-value")
    assert store.get("api-token") == "token-value"
    store.delete("api-token")
    assert store.get("api-token") is None
    assert "OS keychain is unavailable" in capsys.readouterr().err


def test_passphrase_from_environment_skips_the_prompt(tmp_path: Path, monkeypatch) -> None:
    def fail_on_prompt(_prompt: str) -> str:
        raise AssertionError("prompted for a passphrase")

    monkeypatch.setattr("nostr_dev.secrets.getpass.getpass", fail_on_prompt)
    monkeypatch.setenv("NOSTR_DEV_SECRETS_PASSPHRASE", "correct horse battery staple")

    EncryptedFileSecretStore(path=tmp_path / "secrets.enc").set("github-token", "ghp_secret")

    reopened = EncryptedFileSecretStore(path=tmp_path / "secrets.enc")
    assert reopened.get("github-token") == "ghp_secret"
