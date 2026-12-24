"""Top-level key management commands."""

from __future__ import annotations

import sys
from datetime import UTC, datetime

import typer
from rich.console import Console
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlmodel import Session, col, select

from nostr_dev.commands.common import handle_command_errors, managed_session
from nostr_dev.exceptions import ConfigError
from nostr_dev.models import Key
from nostr_dev.secrets import SecretStore, get_secret_store
from nostr_dev.services.nostr import NostrKeyPair, generate_keypair, import_keypair

console = Console(markup=False)
_managed_session = managed_session


@handle_command_errors
def keygen(
    show_secret: bool = typer.Option(
        False,
        "--show-secret",
        help="Display the generated nsec after a confirmation prompt.",
    ),
    force: bool = typer.Option(
        False,
        "--force",
        help="Replace existing stored key metadata instead of refusing to continue.",
    ),
) -> None:
    """Generate a Nostr keypair and store the secret key securely."""
    keypair = generate_keypair()
    with _managed_session() as session:
        secret_store = get_secret_store()
        _store_keypair(session, secret_store, keypair, force=force)
    _print_keypair(keypair, show_secret)


@handle_command_errors
def import_command(
    nsec: str | None = typer.Argument(
        None,
        help=(
            "NIP-19 nsec secret key. Omit this argument to read the nsec from stdin, "
            "for example: cat key.txt | nostr-dev import"
        ),
    ),
    force: bool = typer.Option(
        False,
        "--force",
        help="Replace existing stored key metadata instead of refusing to continue.",
    ),
) -> None:
    """Import a Nostr nsec secret key from an argument or stdin."""
    nsec_value = _read_nsec(nsec)
    keypair = import_keypair(nsec_value)
    with _managed_session() as session:
        secret_store = get_secret_store()
        _store_keypair(session, secret_store, keypair, force=force)
    console.print("Imported Nostr key:", style="green")
    console.print(keypair.npub, style="bold cyan")


@handle_command_errors
def whoami() -> None:
    """Show the currently active Nostr public key."""
    with _managed_session() as session:
        key = _get_active_key(session)
    if key is None:
        console.print("No keys found, run `nostr-dev keygen`.", style="yellow")
        return
    console.print("Active Nostr key:", style="green")
    console.print(key.npub, style="bold cyan")


def _store_keypair(
    session: Session,
    secret_store: SecretStore,
    keypair: NostrKeyPair,
    *,
    force: bool,
) -> Key:
    existing_keys = _list_keys(session)
    if existing_keys and not force:
        raise ConfigError("A Nostr key already exists. Re-run with --force to replace it.")

    # The old secret can't be recovered, so it goes last, once the new key is safely stored.
    replaced_npubs = {key.npub for key in existing_keys}
    key = Key(npub=keypair.npub, created_at=datetime.now(UTC))
    try:
        secret_store.set(keypair.npub, keypair.nsec)
        for existing_key in existing_keys:
            session.delete(existing_key)
        session.flush()
        session.add(key)
        session.commit()
        session.refresh(key)
    except Exception as exc:
        session.rollback()
        if keypair.npub not in replaced_npubs:
            secret_store.delete(keypair.npub)
        if isinstance(exc, IntegrityError):
            raise ConfigError("A Nostr key with this npub already exists.") from exc
        if isinstance(exc, SQLAlchemyError):
            raise ConfigError("Could not store Nostr key metadata.") from exc
        raise

    for npub in replaced_npubs - {keypair.npub}:
        secret_store.delete(npub)
    return key


def _list_keys(session: Session) -> list[Key]:
    statement = select(Key).order_by(col(Key.created_at).desc(), col(Key.id).desc())
    return list(session.exec(statement).all())


def _get_active_key(session: Session) -> Key | None:
    statement = select(Key).order_by(col(Key.created_at).desc(), col(Key.id).desc())
    return session.exec(statement).first()


def _read_nsec(nsec: str | None) -> str:
    if nsec is not None:
        return nsec.strip()

    if sys.stdin.isatty():
        raise ConfigError("No nsec provided. Pass it as an argument or pipe it via stdin.")

    piped_nsec = sys.stdin.read().strip()
    if not piped_nsec:
        raise ConfigError("No nsec provided on stdin.")
    return piped_nsec


def _print_keypair(keypair: NostrKeyPair, show_secret: bool) -> None:
    console.print("Generated Nostr key:", style="green")
    console.print(keypair.npub, style="bold cyan")
    if not show_secret:
        return

    if not typer.confirm("This will display your secret key - continue?", default=False):
        console.print("Secret key hidden.", style="yellow")
        return
    console.print(keypair.nsec, style="bold red")
