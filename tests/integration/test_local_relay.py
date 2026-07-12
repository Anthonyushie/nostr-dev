import asyncio
import os
from uuid import uuid4

import pytest

from nostr_dev.services.nostr import (
    build_subscription_filter,
    build_text_note_event,
    generate_keypair,
)
from nostr_dev.services.relay import PublishStatus, RelayPool

pytestmark = pytest.mark.integration


LOCAL_RELAY_URL = os.environ.get("NOSTR_DEV_INTEGRATION_RELAY_URL", "ws://127.0.0.1:7777")


async def _relay_is_available() -> bool:
    result = await RelayPool(max_retries=0).ping(LOCAL_RELAY_URL, 2.0)
    return result.latency_ms is not None


@pytest.mark.asyncio
async def test_publish_and_subscribe_against_local_nostr_rs_relay() -> None:
    if not await _relay_is_available():
        pytest.skip("local nostr-rs-relay is not available; run `docker compose up -d` first")

    keypair = generate_keypair()
    content = f"nostr-dev integration test {uuid4()}"
    event = build_text_note_event(content, [], keypair.nsec)
    pool = RelayPool([LOCAL_RELAY_URL], max_retries=0)

    publish_results = await pool.publish(event, [LOCAL_RELAY_URL], 5.0)

    assert len(publish_results) == 1
    assert publish_results[0].status is PublishStatus.ACCEPTED

    subscription_filter = build_subscription_filter(
        author=keypair.npub,
        kind=1,
        limit=10,
    )
    fetched_events = []
    for _ in range(5):
        fetched_events = await pool.subscribe(subscription_filter, [LOCAL_RELAY_URL], 3.0)
        if any(
            fetched_event.id().to_hex() == event.id().to_hex() for fetched_event in fetched_events
        ):
            break
        await asyncio.sleep(0.5)

    assert any(fetched_event.content() == content for fetched_event in fetched_events)
