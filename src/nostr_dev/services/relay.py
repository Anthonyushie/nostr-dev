"""Relay connection and ping helpers."""

from __future__ import annotations

import asyncio
import random
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum
from time import perf_counter
from typing import Any, Protocol

import structlog
from nostr_sdk import Client, Event, Filter, RelayUrl, ReqTarget, SendEventTarget

from nostr_dev.exceptions import RelayConnectionError

logger = structlog.get_logger(__name__)


class PingStatus(StrEnum):
    """Relay ping status categories."""

    ONLINE = "Online"
    TIMEOUT = "Timeout"
    CONNECTION_REFUSED = "ConnectionRefused"
    PROTOCOL_ERROR = "ProtocolError"


@dataclass(frozen=True)
class PingResult:
    """Result of a relay ping attempt."""

    url: str
    status: PingStatus
    latency_ms: int | None = None
    error: str | None = None


class PublishStatus(StrEnum):
    """Relay publish status categories."""

    ACCEPTED = "accepted"
    REJECTED = "rejected"
    TIMEOUT = "timeout"


@dataclass(frozen=True)
class PublishResult:
    """Result of publishing one event to one relay."""

    url: str
    status: PublishStatus
    reason: str | None = None


class RelayClient(Protocol):
    """Minimal relay client interface used by RelayPool."""

    async def add_relay(self, url: RelayUrl) -> object:
        """Add a relay URL to the client."""

    async def try_connect(self, timeout: timedelta) -> Any:
        """Try connecting to configured relays."""

    async def send_event(self, event: Event, target: SendEventTarget) -> Any:
        """Send an event to relays."""

    async def fetch_events(self, target: ReqTarget, timeout: timedelta) -> Any:
        """Fetch events from relays."""

    async def disconnect(self) -> object:
        """Disconnect the client."""


ClientFactory = Callable[[], RelayClient]
SleepFunction = Callable[[float], Awaitable[object]]


class RelayPool:
    """Connection manager for one or more Nostr relays."""

    def __init__(
        self,
        urls: Iterable[str] = (),
        *,
        base_delay: float = 0.25,
        max_delay: float = 4.0,
        max_retries: int = 2,
        jitter: float = 0.1,
        client_factory: ClientFactory = Client,
        sleep: SleepFunction = asyncio.sleep,
    ) -> None:
        self.urls = list(urls)
        self.base_delay = base_delay
        self.max_delay = max_delay
        self.max_retries = max_retries
        self.jitter = jitter
        self.client_factory = client_factory
        self.sleep = sleep

    async def ping(self, url: str, timeout_seconds: float) -> PingResult:
        """Connect to a relay and return a status-rich ping result."""
        normalized_url = url.strip()
        last_result: PingResult | None = None

        for attempt in range(self.max_retries + 1):
            result = await self._ping_once(normalized_url, timeout_seconds)
            if result.status is PingStatus.ONLINE:
                return result
            last_result = result

            if result.status is PingStatus.PROTOCOL_ERROR or attempt >= self.max_retries:
                return result

            await self.sleep(self._retry_delay(attempt))

        return last_result or PingResult(normalized_url, PingStatus.PROTOCOL_ERROR)

    async def ping_many(
        self,
        urls: Iterable[str],
        timeout_seconds: float,
    ) -> list[PingResult]:
        """Ping multiple relays concurrently."""
        return list(await asyncio.gather(*(self.ping(url, timeout_seconds) for url in urls)))

    async def publish(
        self,
        event: Event,
        relay_urls: Iterable[str],
        timeout_per_relay: float,
    ) -> list[PublishResult]:
        """Publish an event to each relay concurrently."""
        return list(
            await asyncio.gather(
                *(self._publish_one(event, url, timeout_per_relay) for url in relay_urls)
            )
        )

    async def subscribe(
        self,
        subscription_filter: Filter,
        relay_urls: Iterable[str],
        timeout: float,
    ) -> list[Event]:
        """Fetch and de-duplicate events from relays.

        Raises RelayConnectionError when no relay could be read, and logs partial failures.
        """
        urls = list(relay_urls)
        per_relay_results = await asyncio.gather(
            *(self._subscribe_one(subscription_filter, url, timeout) for url in urls),
            return_exceptions=True,
        )
        deduped: dict[str, Event] = {}
        failures: dict[str, str] = {}
        for url, result in zip(urls, per_relay_results, strict=True):
            if isinstance(result, BaseException):
                failures[url] = str(result)
                continue
            for event in result:
                deduped[event.id().to_hex()] = event
        if failures and len(failures) == len(urls):
            details = "; ".join(f"{url}: {error}" for url, error in failures.items())
            raise RelayConnectionError(f"Could not read from any relay. {details}")
        for url, error in failures.items():
            logger.warning("relay_query_failed", relay=url, error=error)
        return sorted(
            deduped.values(),
            key=lambda event: event.created_at().as_secs(),
            reverse=True,
        )

    async def _subscribe_one(
        self,
        subscription_filter: Filter,
        url: str,
        timeout: float,
    ) -> list[Event]:
        client = self.client_factory()
        try:
            relay_url = RelayUrl.parse(url)
            await client.add_relay(relay_url)
            connect_output = await client.try_connect(timedelta(seconds=timeout))
            if not getattr(connect_output, "success", None):
                raise RelayConnectionError(
                    _failure_message(getattr(connect_output, "failed", None))
                )
            events = await asyncio.wait_for(
                client.fetch_events(
                    ReqTarget.single(relay_url, [subscription_filter]),
                    timedelta(seconds=timeout),
                ),
                timeout=timeout + 0.5,
            )
            return list(events)
        except TimeoutError as exc:
            raise RelayConnectionError("timed out") from exc
        finally:
            await _disconnect_client(client)

    async def _publish_one(
        self,
        event: Event,
        url: str,
        timeout_per_relay: float,
    ) -> PublishResult:
        client = self.client_factory()
        try:
            relay_url = RelayUrl.parse(url)
            await client.add_relay(relay_url)
            connect_output = await asyncio.wait_for(
                client.try_connect(timedelta(seconds=timeout_per_relay)),
                timeout=timeout_per_relay + 0.5,
            )
            if not getattr(connect_output, "success", None):
                return PublishResult(
                    url=url,
                    status=PublishStatus.REJECTED,
                    reason=_failure_message(getattr(connect_output, "failed", None)),
                )
            output = await asyncio.wait_for(
                client.send_event(event, SendEventTarget.to([relay_url])),
                timeout=timeout_per_relay,
            )
            if getattr(output, "success", None):
                return PublishResult(url=url, status=PublishStatus.ACCEPTED)
            return PublishResult(
                url=url,
                status=PublishStatus.REJECTED,
                reason=_failure_message(getattr(output, "failed", None)),
            )
        except TimeoutError:
            return PublishResult(url=url, status=PublishStatus.TIMEOUT, reason="timed out")
        except Exception as exc:
            return PublishResult(url=url, status=PublishStatus.REJECTED, reason=str(exc))
        finally:
            await _disconnect_client(client)

    async def _ping_once(self, url: str, timeout_seconds: float) -> PingResult:
        started_at = perf_counter()
        client = self.client_factory()
        try:
            relay_url = RelayUrl.parse(url)
            await client.add_relay(relay_url)
            output = await asyncio.wait_for(
                client.try_connect(timedelta(seconds=timeout_seconds)),
                timeout=timeout_seconds + 0.5,
            )
            if getattr(output, "success", None):
                return PingResult(
                    url=url,
                    status=PingStatus.ONLINE,
                    latency_ms=max(1, int((perf_counter() - started_at) * 1000)),
                )

            failure = _failure_message(getattr(output, "failed", None))
            return PingResult(url=url, status=_classify_failure(failure), error=failure)
        except TimeoutError:
            return PingResult(url=url, status=PingStatus.TIMEOUT, error="connection timed out")
        except ConnectionRefusedError:
            return PingResult(
                url=url,
                status=PingStatus.CONNECTION_REFUSED,
                error="connection refused",
            )
        except OSError as exc:
            return PingResult(url=url, status=_classify_failure(str(exc)), error=str(exc))
        except Exception as exc:
            return PingResult(url=url, status=_classify_failure(str(exc)), error=str(exc))
        finally:
            await _disconnect_client(client)

    def _retry_delay(self, attempt: int) -> float:
        delay = float(min(self.max_delay, self.base_delay * (2**attempt)))
        if self.jitter <= 0:
            return delay
        jitter = float(random.uniform(0, delay * self.jitter))
        return delay + jitter


async def _disconnect_client(client: RelayClient) -> None:
    try:
        await client.disconnect()
    except Exception:
        return


def _failure_message(failed: object) -> str:
    if not failed:
        return "connection failed"
    if isinstance(failed, dict):
        return "; ".join(str(reason) for reason in failed.values())
    return str(failed)


def _classify_failure(message: str) -> PingStatus:
    normalized = message.lower()
    if "timeout" in normalized or "timed out" in normalized:
        return PingStatus.TIMEOUT
    if (
        "refused" in normalized
        or "actively refused" in normalized
        or "connection reset" in normalized
        or "os error 10061" in normalized
    ):
        return PingStatus.CONNECTION_REFUSED
    return PingStatus.PROTOCOL_ERROR
