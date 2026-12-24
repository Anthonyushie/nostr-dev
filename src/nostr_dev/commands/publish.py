"""Publish Nostr notes."""

from __future__ import annotations

import asyncio

import typer
from nostr_sdk import Event
from rich.console import Console
from rich.table import Table
from sqlmodel import Session, col, select

from nostr_dev.commands.common import handle_command_errors, managed_session
from nostr_dev.exceptions import ConfigError, SecretStoreError
from nostr_dev.models import Key, Relay
from nostr_dev.secrets import get_secret_store
from nostr_dev.services.nostr import build_text_note_event
from nostr_dev.services.relay import PublishResult, PublishStatus, RelayPool

console = Console(markup=False)
_managed_session = managed_session


@handle_command_errors
def publish(
    content: str = typer.Argument(..., help="Text note content to publish."),
    timeout_seconds: float = typer.Option(
        8.0,
        "--timeout",
        min=0.1,
        help="Per-relay publish timeout in seconds.",
    ),
) -> None:
    """Publish a NIP-01 text note to all active relays."""
    with _managed_session() as session:
        active_key = _get_active_key(session)
        relay_urls = _active_relay_urls(session)
        if active_key is None:
            raise ConfigError("No keys found, run `nostr-dev keygen`.")
        if not relay_urls:
            raise ConfigError("No active relays found. Run `nostr-dev relay add <url>`.")

        nsec = get_secret_store().get(active_key.npub)
        if nsec is None:
            raise SecretStoreError("Secret key was not found for the active npub.")

    event = build_text_note_event(content, [], nsec)
    results = asyncio.run(_publish_event(event, relay_urls, timeout_seconds))
    accepted_count = sum(result.status is PublishStatus.ACCEPTED for result in results)

    console.print(f"Event ID: {event.id().to_hex()}", style="bold cyan")
    console.print(f"{accepted_count}/{len(results)} relays confirmed")
    _print_publish_results(results)
    if accepted_count == 0:
        raise typer.Exit(1)


async def _publish_event(
    event: Event,
    relay_urls: list[str],
    timeout_seconds: float,
) -> list[PublishResult]:
    pool = RelayPool(relay_urls)
    return await pool.publish(event, relay_urls, timeout_seconds)


def _print_publish_results(results: list[PublishResult]) -> None:
    table = Table(title="Publish Results")
    table.add_column("Relay", style="cyan")
    table.add_column("Status")
    table.add_column("Reason")
    for result in results:
        table.add_row(result.url, result.status.value, result.reason or "-")
    console.print(table)


def _get_active_key(session: Session) -> Key | None:
    statement = select(Key).order_by(col(Key.created_at).desc(), col(Key.id).desc())
    return session.exec(statement).first()


def _active_relay_urls(session: Session) -> list[str]:
    statement = select(Relay).where(Relay.is_active).order_by(col(Relay.url).asc())
    return [relay.url for relay in session.exec(statement).all()]
