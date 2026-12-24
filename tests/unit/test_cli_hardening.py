from pathlib import Path

import pytest
import structlog
import typer
from typer.testing import CliRunner

from nostr_dev.cli import app
from nostr_dev.commands.common import handle_command_errors, set_debug_enabled
from nostr_dev.logging import setup_logging


def test_main_flags_propagate_to_logging(tmp_path: Path, monkeypatch) -> None:
    calls: list[tuple[bool, bool]] = []
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(
        "nostr_dev.cli.setup_logging",
        lambda verbose, debug: calls.append((verbose, debug)),
    )

    result = CliRunner().invoke(app, ["--verbose", "--debug", "whoami"])

    assert result.exit_code == 0
    assert calls == [(True, True)]


def test_log_lines_stay_out_of_command_output(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    local_app = typer.Typer()

    @local_app.command()
    def lookup() -> None:
        setup_logging(verbose=False, debug=False)
        structlog.get_logger("test").warning("quota_low")
        typer.echo("result")

    result = CliRunner().invoke(local_app)

    assert result.stdout == "result\n"
    assert "quota_low" in result.stderr


def test_unexpected_command_error_is_short_without_debug(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    local_app = typer.Typer()

    @local_app.command()
    @handle_command_errors
    def boom() -> None:
        setup_logging(verbose=False, debug=False)
        raise RuntimeError("database door stuck")

    set_debug_enabled(False)
    result = CliRunner().invoke(local_app)

    assert result.exit_code == 1
    assert "Unexpected error: database door stuck" in result.stderr
    assert "Run with --debug for full traceback" in result.stderr
    assert "Traceback" not in result.output
    log_file = tmp_path / ".nostr-dev" / "logs" / "nostr-dev.log"
    assert "Traceback" in log_file.read_text(encoding="utf-8")


def test_unexpected_command_error_reraises_with_debug() -> None:
    local_app = typer.Typer()

    @local_app.command()
    @handle_command_errors
    def boom() -> None:
        raise RuntimeError("database door stuck")

    set_debug_enabled(True)
    result = CliRunner().invoke(local_app)
    set_debug_enabled(False)

    assert result.exit_code != 0
    assert isinstance(result.exception, RuntimeError)


def test_nostr_dev_error_is_clean_without_traceback() -> None:
    local_app = typer.Typer()

    @local_app.command()
    @handle_command_errors
    def fail() -> None:
        from nostr_dev.exceptions import ConfigError

        raise ConfigError("bad config")

    result = CliRunner().invoke(local_app)

    assert result.exit_code == 1
    assert "bad config" in result.stderr
    assert "Traceback" not in result.stderr


@pytest.fixture(autouse=True)
def reset_debug() -> None:
    set_debug_enabled(False)
    yield
    set_debug_enabled(False)
