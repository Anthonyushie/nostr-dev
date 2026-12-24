import asyncio
from datetime import timedelta
from typing import Any

import pytest
from nostr_sdk import Event, Filter, RelayUrl, ReqTarget, SendEventTarget

from nostr_dev.exceptions import RelayConnectionError
from nostr_dev.services.nostr import build_text_note_event, generate_keypair
from nostr_dev.services.relay import PublishStatus, RelayPool


class FakeOutput:
    def __init__(
        self,
        *,
        success: list[object] | None = None,
        failed: dict[object, str] | None = None,
    ) -> None:
        self.success = success or []
        self.failed = failed or {}


class FakeClient:
    def __init__(self, events: list[Event] | None = None) -> None:
        self.events = events or []
        self.url = ""

    async def add_relay(self, url: RelayUrl) -> None:
        self.url = str(url)

    async def try_connect(self, _timeout: timedelta) -> Any:
        return FakeOutput(success=[object()])

    async def send_event(self, _event: Event, _target: SendEventTarget) -> FakeOutput:
        if "accepted" in self.url:
            return FakeOutput(success=[self.url])
        if "timeout" in self.url:
            await asyncio.sleep(10)
        return FakeOutput(failed={self.url: "rejected by relay"})

    async def fetch_events(self, _target: ReqTarget, _timeout: timedelta) -> list[Event]:
        return self.events

    async def disconnect(self) -> None:
        return None


def test_publish_reports_per_relay_statuses() -> None:
    event = build_text_note_event("hello", [], generate_keypair().nsec)
    pool = RelayPool(
        client_factory=FakeClient,
        max_retries=0,
    )

    results = asyncio.run(
        pool.publish(
            event,
            [
                "wss://accepted.example",
                "wss://rejected.example",
                "wss://timeout.example",
            ],
            0.1,
        )
    )

    assert [result.status for result in results] == [
        PublishStatus.ACCEPTED,
        PublishStatus.REJECTED,
        PublishStatus.TIMEOUT,
    ]


def test_subscribe_deduplicates_events_across_relays() -> None:
    keypair = generate_keypair()
    first = build_text_note_event("first", [], keypair.nsec)
    second = build_text_note_event("second", [], keypair.nsec)
    pool = RelayPool(client_factory=lambda: FakeClient([first, first, second]), max_retries=0)

    events = asyncio.run(
        pool.subscribe(
            Filter().kind(first.kind()),
            ["wss://relay-one.example", "wss://relay-two.example"],
            1,
        )
    )

    assert {event.id().to_hex() for event in events} == {first.id().to_hex(), second.id().to_hex()}
    assert len(events) == 2


class UnreachableClient(FakeClient):
    async def try_connect(self, _timeout: timedelta) -> Any:
        return FakeOutput(failed={"relay": "connection refused"})


def test_subscribe_keeps_events_when_one_relay_is_down() -> None:
    event = build_text_note_event("hello", [], generate_keypair().nsec)
    clients = iter([FakeClient([event]), UnreachableClient()])
    pool = RelayPool(client_factory=lambda: next(clients), max_retries=0)

    events = asyncio.run(
        pool.subscribe(Filter(), ["wss://relay-one.example", "wss://relay-two.example"], 1)
    )

    assert [found.id().to_hex() for found in events] == [event.id().to_hex()]


def test_subscribe_raises_when_every_relay_is_down() -> None:
    pool = RelayPool(client_factory=UnreachableClient, max_retries=0)

    with pytest.raises(RelayConnectionError, match="wss://relay.example: connection refused"):
        asyncio.run(pool.subscribe(Filter(), ["wss://relay.example"], 1))
