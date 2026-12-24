"""Shared CLI command helpers."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import wraps

import structlog
import typer
from rich.console import Console
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session, SQLModel

from nostr_dev.config import load_config
from nostr_dev.db import create_db_engine, get_session
from nostr_dev.exceptions import ConfigError, NostrDevError

# Notes and GitHub titles come from strangers. As markup, a stray "[/b]" would crash the output.
console = Console(markup=False)
err_console = Console(stderr=True, markup=False)
debug_enabled = False


def set_debug_enabled(value: bool) -> None:
    """Set whether unexpected command exceptions should be re-raised."""
    global debug_enabled
    debug_enabled = value


def handle_command_errors[**P, R](command: Callable[P, R]) -> Callable[P, R]:
    """Print clean CLI errors for expected failures and short errors otherwise."""

    @wraps(command)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return command(*args, **kwargs)
        except NostrDevError as exc:
            err_console.print(str(exc), style="red")
            raise typer.Exit(1) from exc
        except typer.Exit:
            raise
        except Exception as exc:
            # The log file keeps debug lines; the terminal only shows them with --debug.
            structlog.get_logger(__name__).debug("unexpected_cli_error", exc_info=True)
            if debug_enabled:
                raise
            err_console.print(
                f"Unexpected error: {exc}. Run with --debug for full traceback.",
                style="red",
            )
            raise typer.Exit(1) from exc

    return wrapper


@contextmanager
def managed_session() -> Iterator[Session]:
    """Yield a command session after ensuring the local database exists."""
    ensure_database()
    try:
        with get_session() as session:
            yield session
    except SQLAlchemyError as exc:
        raise ConfigError("Database operation failed.") from exc


def ensure_database() -> None:
    """Ensure database tables exist for command execution."""
    try:
        config = load_config()
        engine = create_db_engine(config)
        try:
            SQLModel.metadata.create_all(engine)
        finally:
            engine.dispose()
    except NostrDevError:
        raise
    except SQLAlchemyError as exc:
        raise ConfigError("Database setup failed.") from exc
    except OSError as exc:
        raise ConfigError("Could not prepare nostr-dev data directory.") from exc
