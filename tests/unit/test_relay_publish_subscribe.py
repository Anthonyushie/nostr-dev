import asyncio
from datetime import timedelta
from typing import Any

from nostr_sdk import Event, Filter, RelayUrl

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


class FakeEvents:
    def __init__(self, events: list[Event]) -> None:
        self.events = events

    def to_vec(self) -> list[Event]:
        return self.events


class FakeClient:
    def __init__(self, events: list[Event] | None = None) -> None:
        self.events = events or []
        self.sent_urls: list[str] = []

    async def add_relay(self, _url: RelayUrl) -> None:
        return None

    async def try_connect(self, _timeout: timedelta) -> Any:
        return FakeOutput(success=[object()])

    async def send_event_to(self, urls: list[RelayUrl], _event: Event) -> FakeOutput:
        self.sent_urls.extend(str(url) for url in urls)
        url = str(urls[0])
        if "accepted" in url:
            return FakeOutput(success=[urls[0]])
        if "timeout" in url:
            await asyncio.sleep(10)
        return FakeOutput(failed={urls[0]: "rejected by relay"})

    async def fetch_events_from(
        self,
        _urls: list[RelayUrl],
        _subscription_filter: Filter,
        _timeout: timedelta,
    ) -> FakeEvents:
        return FakeEvents(self.events)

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
