"""Query Nostr events."""

from __future__ import annotations

import asyncio
import unicodedata
from datetime import UTC, datetime

import typer
from nostr_sdk import Event, Filter
from rich.console import Console
from rich.table import Table
from sqlmodel import Session, col, select

from nostr_dev.commands.common import handle_command_errors, managed_session
from nostr_dev.exceptions import ConfigError
from nostr_dev.models import Relay
from nostr_dev.services.nostr import NostrEventSummary, build_subscription_filter, summarize_event
from nostr_dev.services.relay import RelayPool

console = Console(markup=False)
_managed_session = managed_session


@handle_command_errors
def events(
    author: str | None = typer.Option(None, "--author", help="Filter by author npub."),
    limit: int = typer.Option(20, "--limit", min=1, help="Maximum number of events to show."),
    kind: int | None = typer.Option(None, "--kind", min=0, help="Filter by event kind."),
    timeout_seconds: float = typer.Option(
        8.0,
        "--timeout",
        min=0.1,
        help="Subscription timeout in seconds.",
    ),
) -> None:
    """Query active relays for Nostr events."""
    with _managed_session() as session:
        relay_urls = _active_relay_urls(session)
    if not relay_urls:
        raise ConfigError("No active relays found. Run `nostr-dev relay add <url>`.")

    subscription_filter = build_subscription_filter(author=author, kind=kind, limit=limit)
    sdk_events = asyncio.run(_subscribe_events(subscription_filter, relay_urls, timeout_seconds))
    summaries = [summarize_event(event) for event in sdk_events[:limit]]
    _print_events(summaries)


async def _subscribe_events(
    subscription_filter: Filter,
    relay_urls: list[str],
    timeout_seconds: float,
) -> list[Event]:
    pool = RelayPool(relay_urls)
    return await pool.subscribe(subscription_filter, relay_urls, timeout_seconds)


def _print_events(event_summaries: list[NostrEventSummary]) -> None:
    table = Table(title="Nostr Events")
    table.add_column("Author", style="cyan")
    table.add_column("Kind")
    table.add_column("Created")
    table.add_column("Content")
    for event in event_summaries:
        table.add_row(
            event.author,
            str(event.kind),
            _format_timestamp(event.created_at),
            _preview(event.content),
        )
    console.print(table)


def _preview(content: str, max_length: int = 80) -> str:
    # Drop control characters so a note can't send escape codes to the reader's terminal.
    visible = "".join(
        character
        for character in content
        if character.isspace() or unicodedata.category(character) != "Cc"
    )
    normalized = " ".join(visible.split())
    if len(normalized) <= max_length:
        return normalized
    return f"{normalized[: max_length - 1]}..."


def _format_timestamp(timestamp: int) -> str:
    return datetime.fromtimestamp(timestamp, tz=UTC).isoformat(timespec="seconds")


def _active_relay_urls(session: Session) -> list[str]:
    statement = select(Relay).where(Relay.is_active).order_by(col(Relay.url).asc())
    return [relay.url for relay in session.exec(statement).all()]
