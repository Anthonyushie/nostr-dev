from nostr_dev.models import GitHubEventType
from nostr_dev.services.mapper import (
    github_event_to_nostr_payload,
    issue_to_event,
    pull_request_to_event,
    release_to_event,
)


def test_pull_request_mapping() -> None:
    event = pull_request_to_event(
        "octocat/hello-world",
        {
            "number": 35120,
            "title": "Improve package relay",
            "html_url": "https://github.com/octocat/hello-world/pull/35120",
            "created_at": "2026-07-12T10:00:00Z",
        },
    )
    payload = github_event_to_nostr_payload(event)

    assert event.repo == "octocat/hello-world"
    assert event.event_type is GitHubEventType.PULL_REQUEST
    assert event.external_id == "35120"
    assert event.title == "PR #35120 Improve package relay"
    assert payload.content == (
        "[octocat/hello-world] PR #35120 Improve package relay\n"
        "https://github.com/octocat/hello-world/pull/35120"
    )
    assert payload.tags == [
        ["r", "https://github.com/octocat/hello-world/pull/35120"],
        ["repo", "octocat/hello-world"],
        ["type", "pull_request"],
        ["url", "https://github.com/octocat/hello-world/pull/35120"],
    ]


def test_release_mapping() -> None:
    event = release_to_event(
        "octocat/hello-world",
        {
            "id": 99,
            "tag_name": "v1.2.3",
            "name": "v1.2.3",
            "html_url": "https://github.com/octocat/hello-world/releases/tag/v1.2.3",
            "published_at": "2026-07-12T11:00:00Z",
        },
    )
    payload = github_event_to_nostr_payload(event)

    assert event.event_type is GitHubEventType.RELEASE
    assert event.external_id == "99"
    assert event.title == "Release v1.2.3"
    assert payload.content == (
        "[octocat/hello-world] Release v1.2.3\n"
        "https://github.com/octocat/hello-world/releases/tag/v1.2.3"
    )
    assert ["type", "release"] in payload.tags


def test_issue_mapping() -> None:
    event = issue_to_event(
        "octocat/hello-world",
        {
            "number": 42,
            "title": "Fix the frobnicator",
            "html_url": "https://github.com/octocat/hello-world/issues/42",
            "created_at": "2026-07-12T12:00:00Z",
        },
    )
    payload = github_event_to_nostr_payload(event)

    assert event.event_type is GitHubEventType.ISSUE
    assert event.external_id == "42"
    assert event.title == "Issue #42 Fix the frobnicator"
    assert payload.content == (
        "[octocat/hello-world] Issue #42 Fix the frobnicator\n"
        "https://github.com/octocat/hello-world/issues/42"
    )
    assert ["type", "issue"] in payload.tags
