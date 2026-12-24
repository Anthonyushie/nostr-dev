import asyncio
from datetime import UTC, datetime

import httpx
import pytest
import respx

from nostr_dev.exceptions import GitHubAPIError, GitHubRateLimitError
from nostr_dev.services.github import GitHubClient


@respx.mock
def test_validate_token_with_valid_scope() -> None:
    respx.get("https://api.github.com/user").mock(
        return_value=httpx.Response(
            200,
            json={"login": "octocat"},
            headers={"X-OAuth-Scopes": "repo, read:user"},
        )
    )

    user = asyncio.run(GitHubClient("ghp_valid").validate_token())

    assert user.login == "octocat"


@respx.mock
def test_validate_token_rejects_invalid_token() -> None:
    respx.get("https://api.github.com/user").mock(return_value=httpx.Response(401))

    with pytest.raises(GitHubAPIError, match="invalid or expired"):
        asyncio.run(GitHubClient("bad-token").validate_token())


@respx.mock
def test_validate_token_rejects_insufficient_scopes() -> None:
    respx.get("https://api.github.com/user").mock(
        return_value=httpx.Response(
            200,
            json={"login": "octocat"},
            headers={"X-OAuth-Scopes": "gist, read:user"},
        )
    )

    with pytest.raises(GitHubAPIError, match="missing required repository access scope"):
        asyncio.run(GitHubClient("ghp_no_repo").validate_token())


@respx.mock
def test_validate_token_allows_fine_grained_token_without_scope_header() -> None:
    respx.get("https://api.github.com/user").mock(
        return_value=httpx.Response(200, json={"login": "octocat"})
    )

    user = asyncio.run(GitHubClient("github_pat_fine_grained").validate_token())

    assert user.login == "octocat"


@respx.mock
def test_get_repo_returns_repository() -> None:
    respx.get("https://api.github.com/repos/octocat/hello-world").mock(
        return_value=httpx.Response(
            200,
            json={
                "name": "hello-world",
                "full_name": "octocat/hello-world",
                "html_url": "https://github.com/octocat/hello-world",
                "owner": {"login": "octocat"},
                "private": False,
            },
        )
    )

    repo = asyncio.run(GitHubClient("ghp_valid").get_repo("octocat", "hello-world"))

    assert repo.owner == "octocat"
    assert repo.repo == "hello-world"
    assert repo.full_name == "octocat/hello-world"
    assert repo.private is False


@respx.mock
def test_get_repo_raises_for_missing_repository() -> None:
    respx.get("https://api.github.com/repos/octocat/missing").mock(return_value=httpx.Response(404))

    with pytest.raises(GitHubAPIError, match="not found"):
        asyncio.run(GitHubClient("ghp_valid").get_repo("octocat", "missing"))


@respx.mock
def test_rate_limit_error_includes_reset_time() -> None:
    reset_timestamp = 1_800_000_000
    respx.get("https://api.github.com/user").mock(
        return_value=httpx.Response(
            403,
            headers={
                "X-RateLimit-Remaining": "0",
                "X-RateLimit-Reset": str(reset_timestamp),
            },
        )
    )

    with pytest.raises(GitHubRateLimitError) as exc_info:
        asyncio.run(GitHubClient("ghp_valid").validate_token())

    expected_reset = datetime.fromtimestamp(reset_timestamp, tz=UTC).isoformat(timespec="seconds")
    assert expected_reset in str(exc_info.value)
