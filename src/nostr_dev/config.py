"""Application configuration."""

import tomllib
from pathlib import Path
from typing import Literal, Self

import tomli_w
from pydantic import Field
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

from nostr_dev.exceptions import ConfigError

SecretBackend = Literal["keyring", "file"]


def app_dir() -> Path:
    """Return the nostr-dev application directory."""
    return Path.home() / ".nostr-dev"


def default_config_path() -> Path:
    """Return the default user configuration path."""
    return app_dir() / "config.toml"


def default_db_path() -> Path:
    """Return the default SQLite database path."""
    return app_dir() / "db.sqlite"


def default_log_dir() -> Path:
    """Return the default log directory."""
    return app_dir() / "logs"


class AppConfig(BaseSettings):
    """Non-secret nostr-dev configuration."""

    model_config = SettingsConfigDict(env_prefix="NOSTR_DEV_", extra="ignore")

    default_relays: list[str] = Field(default_factory=list)
    db_path: Path = Field(default_factory=default_db_path)
    log_dir: Path = Field(default_factory=default_log_dir)
    github_api_base_url: str = "https://api.github.com"
    sync_interval_seconds: int = 900
    max_notes_per_repo: int = Field(default=20, ge=0)
    opportunity_labels: list[str] = Field(
        default_factory=lambda: ["good first issue", "help wanted"]
    )
    secret_backend: SecretBackend | None = None

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Let environment variables override values loaded from config.toml."""
        return env_settings, init_settings, dotenv_settings, file_secret_settings

    @classmethod
    def load(cls, config_path: Path | None = None) -> Self:
        """Load configuration from TOML, then apply NOSTR_DEV_* overrides."""
        path = config_path or default_config_path()
        if not path.exists():
            return cls()

        try:
            with path.open("rb") as config_file:
                data = tomllib.load(config_file)
        except OSError as exc:
            raise ConfigError(f"Could not read configuration file: {path}") from exc
        except tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"Configuration file is not valid TOML: {path}") from exc

        try:
            return cls(**data)
        except ValueError as exc:
            raise ConfigError(f"Configuration file contains invalid values: {path}") from exc

    def save(self, config_path: Path | None = None) -> None:
        """Save configuration to TOML."""
        path = config_path or default_config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        data = self.model_dump(mode="json", exclude_none=True)

        try:
            path.write_text(tomli_w.dumps(data), encoding="utf-8")
        except OSError as exc:
            raise ConfigError(f"Could not write configuration file: {path}") from exc


def load_config(config_path: Path | None = None) -> AppConfig:
    """Load application configuration."""
    return AppConfig.load(config_path)


def save_config(config: AppConfig, config_path: Path | None = None) -> None:
    """Save application configuration."""
    config.save(config_path)
