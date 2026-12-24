"""Pure GitHub-to-nostr-dev mapping helpers."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from nostr_dev.models import GitHubEvent, GitHubEventType


@dataclass(frozen=True)
class NostrNotePayload:
    """Nostr note payload derived from a GitHub event."""

    content: str
    tags: list[list[str]]


def pull_request_to_event(repo: str, item: dict[str, Any]) -> GitHubEvent:
    """Map a GitHub pull request API item to a GitHubEvent row."""
    number = _required_int(item, "number")
    title = _required_str(item, "title")
    url = _required_str(item, "html_url")
    return GitHubEvent(
        repo=repo,
        event_type=GitHubEventType.PULL_REQUEST,
        external_id=str(number),
        title=f"PR #{number} {title}",
        url=url,
        created_at=_parse_datetime(item.get("created_at")),
    )


def release_to_event(repo: str, item: dict[str, Any]) -> GitHubEvent:
    """Map a GitHub release API item to a GitHubEvent row."""
    external_id = str(item.get("id") or _required_str(item, "tag_name"))
    title = str(item.get("name") or item.get("tag_name") or "release")
    url = _required_str(item, "html_url")
    return GitHubEvent(
        repo=repo,
        event_type=GitHubEventType.RELEASE,
        external_id=external_id,
        title=f"Release {title}",
        url=url,
        created_at=_parse_datetime(item.get("published_at") or item.get("created_at")),
    )


def issue_to_event(repo: str, item: dict[str, Any]) -> GitHubEvent:
    """Map a GitHub issue API item to a GitHubEvent row."""
    number = _required_int(item, "number")
    title = _required_str(item, "title")
    url = _required_str(item, "html_url")
    return GitHubEvent(
        repo=repo,
        event_type=GitHubEventType.ISSUE,
        external_id=str(number),
        title=f"Issue #{number} {title}",
        url=url,
        created_at=_parse_datetime(item.get("created_at")),
    )


def github_event_to_nostr_payload(event: GitHubEvent) -> NostrNotePayload:
    """Map a GitHubEvent row to a Nostr text note payload."""
    type_label = {
        GitHubEventType.PULL_REQUEST: "PR",
        GitHubEventType.RELEASE: "Release",
        GitHubEventType.ISSUE: "Issue",
    }[event.event_type]
    return NostrNotePayload(
        content=(
            f"[{event.repo}] {type_label} {event.title.removeprefix(type_label).strip()}\n"
            f"{event.url}"
        ),
        tags=[
            ["r", event.url],
            ["repo", event.repo],
            ["type", event.event_type.value],
            ["url", event.url],
        ],
    )


def _required_str(item: dict[str, Any], key: str) -> str:
    value = item.get(key)
    if not isinstance(value, str) or not value:
        raise ValueError(f"GitHub item is missing required string field: {key}")
    return value


def _required_int(item: dict[str, Any], key: str) -> int:
    value = item.get(key)
    if not isinstance(value, int):
        raise ValueError(f"GitHub item is missing required integer field: {key}")
    return value


def _parse_datetime(value: object) -> datetime:
    if not isinstance(value, str) or not value:
        return datetime.now(UTC)
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return datetime.now(UTC)
