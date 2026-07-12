from pathlib import Path

from nostr_dev.config import AppConfig, load_config, save_config


def test_config_load_save_and_env_override_precedence(
    tmp_path: Path,
    monkeypatch,
) -> None:
    config_path = tmp_path / "config.toml"
    file_config = AppConfig(
        default_relays=["wss://relay.from-file.example"],
        db_path=tmp_path / "file.sqlite",
        log_dir=tmp_path / "file-logs",
        github_api_base_url="https://github.from-file.example",
        sync_interval_seconds=60,
        secret_backend="file",
    )
    save_config(file_config, config_path)

    monkeypatch.setenv("NOSTR_DEV_DEFAULT_RELAYS", '["wss://relay.from-env.example"]')
    monkeypatch.setenv("NOSTR_DEV_SYNC_INTERVAL_SECONDS", "120")
    monkeypatch.setenv("NOSTR_DEV_SECRET_BACKEND", "keyring")

    loaded = load_config(config_path)

    assert loaded.default_relays == ["wss://relay.from-env.example"]
    assert loaded.sync_interval_seconds == 120
    assert loaded.secret_backend == "keyring"
    assert loaded.db_path == tmp_path / "file.sqlite"
    assert loaded.log_dir == tmp_path / "file-logs"
    assert loaded.github_api_base_url == "https://github.from-file.example"
