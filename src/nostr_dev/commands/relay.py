"""Relay management commands."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from ipaddress import ip_address
from urllib.parse import urlparse

import typer
from rich.console import Console
from rich.table import Table
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlmodel import Session, col, select

from nostr_dev.commands.common import handle_command_errors, managed_session
from nostr_dev.exceptions import ConfigError
from nostr_dev.models import Relay
from nostr_dev.services.relay import PingResult, PingStatus, RelayPool

relay_app = typer.Typer(
    help="Manage Nostr relays.",
    no_args_is_help=True,
)
console = Console(markup=False)
_managed_session = managed_session


@relay_app.command("add")
@handle_command_errors
def add_relay(
    url: str = typer.Argument(..., help="Relay URL, for example wss://relay.example"),
) -> None:
    """Add a relay to the local database."""
    normalized_url = _validate_relay_url(url)
    with _managed_session() as session:
        relay = Relay(url=normalized_url)
        session.add(relay)
        try:
            session.commit()
        except IntegrityError as exc:
            session.rollback()
            raise ConfigError(f"Relay already exists: {normalized_url}") from exc
        except SQLAlchemyError as exc:
            session.rollback()
            raise ConfigError("Could not add relay.") from exc
    console.print(f"Added relay: {normalized_url}", style="green")


@relay_app.command("list")
@handle_command_errors
def list_relays() -> None:
    """List configured relays."""
    with _managed_session() as session:
        relays = _list_relays(session)
    _print_relay_table(relays)


@relay_app.command("ping")
@handle_command_errors
def ping_relays(
    url: str | None = typer.Argument(
        None,
        help="Optional relay URL. Omit to ping all active relays.",
    ),
    timeout_seconds: float = typer.Option(
        5.0,
        "--timeout",
        min=0.1,
        help="Per-relay timeout in seconds.",
    ),
) -> None:
    """Ping one relay or all active relays."""
    with _managed_session() as session:
        urls = [_validate_relay_url(url)] if url is not None else _active_relay_urls(session)
        if not urls:
            console.print(
                "No active relays found. Run `nostr-dev relay add <url>`.",
                style="yellow",
            )
            return

        results = asyncio.run(_ping_urls(urls, timeout_seconds))
        _update_ping_results(session, results)
    _print_ping_table(results)


@relay_app.command("remove")
@handle_command_errors
def remove_relay(
    url: str = typer.Argument(..., help="Relay URL to remove."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip confirmation prompt."),
) -> None:
    """Remove a relay from the local database."""
    normalized_url = _validate_relay_url(url)
    if not yes and not typer.confirm(f"Remove relay {normalized_url}?", default=False):
        console.print("Relay removal cancelled.", style="yellow")
        return

    with _managed_session() as session:
        relay = session.exec(select(Relay).where(Relay.url == normalized_url)).first()
        if relay is None:
            raise ConfigError(f"Relay not found: {normalized_url}")
        session.delete(relay)
        try:
            session.commit()
        except SQLAlchemyError as exc:
            session.rollback()
            raise ConfigError("Could not remove relay.") from exc
    console.print(f"Removed relay: {normalized_url}", style="green")


async def _ping_urls(urls: list[str], timeout_seconds: float) -> list[PingResult]:
    pool = RelayPool(urls)
    return await pool.ping_many(urls, timeout_seconds)


def _update_ping_results(session: Session, results: list[PingResult]) -> None:
    now = datetime.now(UTC)
    for result in results:
        relay = session.exec(select(Relay).where(Relay.url == result.url)).first()
        if relay is None:
            continue
        if result.status is PingStatus.ONLINE:
            relay.latency_ms = result.latency_ms
            relay.last_seen = now
            relay.is_active = True
        session.add(relay)
    try:
        session.commit()
    except SQLAlchemyError as exc:
        session.rollback()
        raise ConfigError("Could not update relay ping results.") from exc


def _list_relays(session: Session) -> list[Relay]:
    statement = select(Relay).order_by(col(Relay.url).asc())
    return list(session.exec(statement).all())


def _active_relay_urls(session: Session) -> list[str]:
    statement = select(Relay).where(Relay.is_active).order_by(col(Relay.url).asc())
    return [relay.url for relay in session.exec(statement).all()]


def _print_relay_table(relays: list[Relay]) -> None:
    table = Table(title="Relays")
    table.add_column("URL", style="cyan")
    table.add_column("Latency")
    table.add_column("Last Seen")
    table.add_column("Active")
    for relay in relays:
        table.add_row(
            relay.url,
            _format_latency(relay.latency_ms),
            _format_datetime(relay.last_seen),
            "yes" if relay.is_active else "no",
        )
    console.print(table)


def _print_ping_table(results: list[PingResult]) -> None:
    table = Table(title="Relay Ping")
    table.add_column("Relay", style="cyan")
    table.add_column("Status")
    table.add_column("Latency")
    for result in results:
        table.add_row(result.url, result.status.value, _format_latency(result.latency_ms))
    console.print(table)


def _format_latency(latency_ms: int | None) -> str:
    return "-" if latency_ms is None else f"{latency_ms} ms"


def _format_datetime(value: datetime | None) -> str:
    return "-" if value is None else value.isoformat(timespec="seconds")


def _validate_relay_url(url: str) -> str:
    normalized = url.strip()
    parsed = urlparse(normalized)
    is_local_relay = parsed.scheme == "ws" and _is_loopback(parsed.hostname)
    if not parsed.hostname or not (parsed.scheme == "wss" or is_local_relay):
        raise ConfigError(
            "Relay URL must be a well-formed wss:// URL. Only local relays can use ws://."
        )
    return normalized


def _is_loopback(hostname: str | None) -> bool:
    if hostname == "localhost":
        return True
    try:
        return ip_address(hostname or "").is_loopback
    except ValueError:
        return False
