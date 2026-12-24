"""Secret storage helpers."""

from __future__ import annotations

import base64
import getpass
import json
import os
import sys
from abc import ABC, abstractmethod
from collections.abc import Callable
from pathlib import Path

import keyring
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from keyring.errors import KeyringError

from nostr_dev.config import AppConfig, app_dir, load_config
from nostr_dev.exceptions import SecretStoreError

SERVICE_NAME = "nostr-dev"
SECRETS_FILE_NAME = "secrets.enc"
PASSPHRASE_ENV_VAR = "NOSTR_DEV_SECRETS_PASSPHRASE"
SCRYPT_LENGTH = 32
SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 1


class SecretStore(ABC):
    """Abstract interface for secret storage backends."""

    @abstractmethod
    def get(self, key: str) -> str | None:
        """Return a secret value, or None when it does not exist."""

    @abstractmethod
    def set(self, key: str, value: str) -> None:
        """Store a secret value."""

    @abstractmethod
    def delete(self, key: str) -> None:
        """Delete a secret value if present."""


class KeyringSecretStore(SecretStore):
    """Secret store backed by the operating system keychain."""

    def __init__(self, service_name: str = SERVICE_NAME) -> None:
        self.service_name = service_name

    def get(self, key: str) -> str | None:
        try:
            return keyring.get_password(self.service_name, key)
        except KeyringError as exc:
            raise SecretStoreError("Could not read from the operating system keychain.") from exc

    def set(self, key: str, value: str) -> None:
        try:
            keyring.set_password(self.service_name, key, value)
        except KeyringError as exc:
            raise SecretStoreError("Could not write to the operating system keychain.") from exc

    def delete(self, key: str) -> None:
        try:
            keyring.delete_password(self.service_name, key)
        except keyring.errors.PasswordDeleteError:
            return
        except KeyringError as exc:
            raise SecretStoreError("Could not delete from the operating system keychain.") from exc


class EncryptedFileSecretStore(SecretStore):
    """Secret store backed by a Fernet-encrypted file."""

    def __init__(
        self,
        path: Path | None = None,
        passphrase_provider: Callable[[], str] | None = None,
    ) -> None:
        self.path = path or app_dir() / SECRETS_FILE_NAME
        self.passphrase_provider = passphrase_provider or _prompt_passphrase
        self._fernet: Fernet | None = None
        self._salt: bytes | None = None

    def get(self, key: str) -> str | None:
        secrets = self._load()
        return secrets.get(key)

    def set(self, key: str, value: str) -> None:
        secrets = self._load()
        secrets[key] = value
        self._save(secrets)

    def delete(self, key: str) -> None:
        secrets = self._load()
        if key in secrets:
            del secrets[key]
            self._save(secrets)

    def _load(self) -> dict[str, str]:
        if not self.path.exists():
            return {}

        try:
            envelope = json.loads(self.path.read_text(encoding="utf-8"))
            salt = base64.urlsafe_b64decode(envelope["salt"])
            token = envelope["token"].encode("utf-8")
            decrypted = self._get_fernet(salt).decrypt(token)
            loaded = json.loads(decrypted.decode("utf-8"))
        except (OSError, KeyError, ValueError, InvalidToken) as exc:
            raise SecretStoreError("Could not read encrypted secrets file.") from exc

        if not isinstance(loaded, dict) or not all(
            isinstance(key, str) and isinstance(value, str) for key, value in loaded.items()
        ):
            raise SecretStoreError("Encrypted secrets file contains invalid data.")

        return loaded

    def _save(self, secrets: dict[str, str]) -> None:
        salt = self._salt or os.urandom(16)
        payload = json.dumps(secrets, sort_keys=True).encode("utf-8")
        token = self._get_fernet(salt).encrypt(payload).decode("utf-8")
        envelope = {
            "version": 1,
            "kdf": "scrypt",
            "scrypt": {"n": SCRYPT_N, "r": SCRYPT_R, "p": SCRYPT_P},
            "salt": base64.urlsafe_b64encode(salt).decode("utf-8"),
            "token": token,
        }

        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(envelope, sort_keys=True), encoding="utf-8")
        except OSError as exc:
            raise SecretStoreError("Could not write encrypted secrets file.") from exc

    def _get_fernet(self, salt: bytes) -> Fernet:
        if self._fernet is None or self._salt != salt:
            passphrase = self.passphrase_provider()
            self._salt = salt
            self._fernet = Fernet(_derive_fernet_key(passphrase, salt))
        return self._fernet


def get_secret_store(config: AppConfig | None = None) -> SecretStore:
    """Return the configured secret store, falling back to encrypted file storage."""
    app_config = config or load_config()

    if app_config.secret_backend == "file":
        return EncryptedFileSecretStore()

    if app_config.secret_backend == "keyring":
        if not _keyring_available():
            raise SecretStoreError("The operating system keychain is not available.")
        return KeyringSecretStore()

    if _keyring_available():
        return KeyringSecretStore()

    print(
        "Warning: OS keychain is unavailable; using encrypted file secrets. "
        "Secrets remain encrypted at rest, but security depends on your passphrase.",
        file=sys.stderr,
    )
    return EncryptedFileSecretStore()


def _prompt_passphrase() -> str:
    passphrase = os.environ.get(PASSPHRASE_ENV_VAR) or getpass.getpass(
        "nostr-dev secrets passphrase: "
    )
    if not passphrase:
        raise SecretStoreError("A passphrase is required for encrypted file secrets.")
    return passphrase


def _derive_fernet_key(passphrase: str, salt: bytes) -> bytes:
    kdf = Scrypt(salt=salt, length=SCRYPT_LENGTH, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P)
    key = kdf.derive(passphrase.encode("utf-8"))
    return base64.urlsafe_b64encode(key)


def _keyring_available() -> bool:
    try:
        return keyring.get_keyring().priority > 0
    except (KeyringError, RuntimeError):
        return False
