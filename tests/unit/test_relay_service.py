import asyncio
from collections.abc import Callable
from datetime import timedelta
from time import perf_counter
from typing import Any

from nostr_sdk import RelayUrl

from nostr_dev.services.relay import PingStatus, RelayPool


class FakeOutput:
    def __init__(
        self,
        *,
        success: list[object] | None = None,
        failed: dict[object, str] | None = None,
    ) -> None:
        self.success = success or []
        self.failed = failed or {}


class FakeRelayClient:
    def __init__(
        self,
        connector: Callable[[timedelta], Any],
    ) -> None:
        self.connector = connector
        self.disconnected = False

    async def add_relay(self, _url: RelayUrl) -> None:
        return None

    async def try_connect(self, timeout: timedelta) -> Any:
        result = self.connector(timeout)
        if asyncio.iscoroutine(result):
            return await result
        return result

    async def disconnect(self) -> None:
        self.disconnected = True


def test_ping_classifies_success() -> None:
    client = FakeRelayClient(lambda _timeout: FakeOutput(success=[object()]))
    pool = RelayPool(client_factory=lambda: client, max_retries=0)

    result = asyncio.run(pool.ping("wss://relay.example", 1))

    assert result.status is PingStatus.ONLINE
    assert result.latency_ms is not None
    assert client.disconnected


def test_ping_classifies_timeout() -> None:
    client = FakeRelayClient(lambda _timeout: FakeOutput(failed={object(): "timeout"}))
    pool = RelayPool(client_factory=lambda: client, max_retries=0)

    result = asyncio.run(pool.ping("wss://relay.example", 1))

    assert result.status is PingStatus.TIMEOUT


def test_ping_classifies_connection_refused() -> None:
    def connector(_timeout: timedelta) -> FakeOutput:
        raise ConnectionRefusedError("connection refused")

    pool = RelayPool(client_factory=lambda: FakeRelayClient(connector), max_retries=0)

    result = asyncio.run(pool.ping("wss://relay.example", 1))

    assert result.status is PingStatus.CONNECTION_REFUSED


def test_ping_classifies_protocol_error() -> None:
    pool = RelayPool(client_factory=lambda: FakeRelayClient(lambda _timeout: None), max_retries=0)

    result = asyncio.run(pool.ping("not-a-relay-url", 1))

    assert result.status is PingStatus.PROTOCOL_ERROR


def test_concurrent_ping_timeout_does_not_block_on_slow_relay() -> None:
    async def slow_connector(_timeout: timedelta) -> FakeOutput:
        await asyncio.sleep(10)
        return FakeOutput(success=[object()])

    clients = iter(
        [
            FakeRelayClient(slow_connector),
            FakeRelayClient(lambda _timeout: FakeOutput(success=[object()])),
        ]
    )
    pool = RelayPool(client_factory=lambda: next(clients), max_retries=0)

    started_at = perf_counter()
    results = asyncio.run(pool.ping_many(["wss://slow.example", "wss://fast.example"], 0.1))
    elapsed = perf_counter() - started_at

    assert elapsed < 1.0
    assert [result.status for result in results] == [PingStatus.TIMEOUT, PingStatus.ONLINE]
