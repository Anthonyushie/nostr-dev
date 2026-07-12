"""Nostr key management helpers."""

from dataclasses import dataclass

from nostr_sdk import Event, EventBuilder, Filter, Keys, Kind, PublicKey, Tag, Timestamp

from nostr_dev.exceptions import ConfigError


@dataclass(frozen=True)
class NostrKeyPair:
    """A Nostr keypair encoded with NIP-19 bech32 strings."""

    npub: str
    nsec: str


@dataclass(frozen=True)
class NostrEventSummary:
    """Display-friendly projection of a Nostr event."""

    event_id: str
    author: str
    kind: int
    content: str
    created_at: int


def generate_keypair() -> NostrKeyPair:
    """Generate a fresh Nostr keypair."""
    keys = Keys.generate()
    return _keypair_from_sdk_keys(keys)


def import_keypair(nsec: str) -> NostrKeyPair:
    """Validate and import a NIP-19 nsec string."""
    normalized_nsec = nsec.strip()
    if not normalized_nsec.startswith("nsec1"):
        raise ConfigError("Invalid Nostr secret key: expected an nsec string.")

    try:
        keys = Keys.parse(normalized_nsec)
    except Exception as exc:
        raise ConfigError("Invalid Nostr secret key: could not decode nsec.") from exc

    keypair = _keypair_from_sdk_keys(keys)
    if keypair.nsec != normalized_nsec:
        raise ConfigError("Invalid Nostr secret key: expected an nsec string.")
    return keypair


def build_text_note_event(
    content: str,
    tags: list[list[str]],
    nsec: str,
) -> Event:
    """Build and sign a NIP-01 kind:1 text note event."""
    if not content.strip():
        raise ConfigError("Cannot publish an empty note.")

    try:
        keys = Keys.parse(nsec.strip())
        parsed_tags = [Tag.parse(tag) for tag in tags]
        return EventBuilder.text_note(content).tags(parsed_tags).sign_with_keys(keys)
    except ConfigError:
        raise
    except Exception as exc:
        raise ConfigError("Could not build and sign Nostr event.") from exc


def build_subscription_filter(
    *,
    author: str | None = None,
    kind: int | None = None,
    limit: int | None = None,
    since: int | None = None,
    until: int | None = None,
) -> Filter:
    """Build a Nostr subscription filter."""
    subscription_filter = Filter()
    try:
        if author is not None:
            subscription_filter = subscription_filter.author(PublicKey.parse(author))
        if kind is not None:
            subscription_filter = subscription_filter.kind(Kind(kind))
        if limit is not None:
            subscription_filter = subscription_filter.limit(limit)
        if since is not None:
            subscription_filter = subscription_filter.since(Timestamp.from_secs(since))
        if until is not None:
            subscription_filter = subscription_filter.until(Timestamp.from_secs(until))
    except Exception as exc:
        raise ConfigError("Could not build Nostr subscription filter.") from exc
    return subscription_filter


def summarize_event(event: Event) -> NostrEventSummary:
    """Convert an SDK Event into display-friendly values."""
    return NostrEventSummary(
        event_id=event.id().to_hex(),
        author=event.author().to_bech32(),
        kind=event.kind().as_u16(),
        content=event.content(),
        created_at=event.created_at().as_secs(),
    )


def _keypair_from_sdk_keys(keys: Keys) -> NostrKeyPair:
    return NostrKeyPair(
        npub=keys.public_key().to_bech32(),
        nsec=keys.secret_key().to_bech32(),
    )
