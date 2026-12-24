"""GitHub API client helpers."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from typing import Any

import httpx
import structlog

from nostr_dev.exceptions import GitHubAPIError, GitHubRateLimitError

GITHUB_TOKEN_SECRET_KEY = "github_token"
LOW_RATE_LIMIT_THRESHOLD = 10
DEFAULT_OPPORTUNITY_LABELS = ("good first issue", "help wanted")
MAX_CONCURRENT_REQUESTS = 10

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class GitHubUser:
    """Authenticated GitHub user."""

    login: str


@dataclass(frozen=True)
class GitHubRepository:
    """GitHub repository metadata needed by nostr-dev."""

    owner: str
    repo: str
    full_name: str
    html_url: str
    private: bool


@dataclass(frozen=True)
class GitHubOpportunityIssue:
    """Open GitHub issue that matches one or more opportunity labels."""

    repo: str
    number: int
    title: str
    url: str
    labels: tuple[str, ...]


@dataclass(frozen=True)
class MergedPullRequest:
    """Merged GitHub pull request and how much it was discussed."""

    number: int
    title: str
    url: str
    comments: int


@dataclass(frozen=True)
class PublishedRelease:
    """Published GitHub release."""

    name: str
    url: str
    published_on: date
    prerelease: bool


class GitHubClient:
    """Small async GitHub API wrapper."""

    def __init__(
        self,
        token: str,
        *,
        base_url: str = "https://api.github.com",
        timeout: float = 10.0,
    ) -> None:
        self.token = token.strip()
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    async def validate_token(self) -> GitHubUser:
        """Validate the configured token and return the authenticated user."""
        response = await self._request("GET", "/user")
        if response.status_code == 401:
            raise GitHubAPIError("GitHub token is invalid or expired.")
        if response.status_code >= 400:
            raise GitHubAPIError(f"GitHub token validation failed: HTTP {response.status_code}.")

        self._validate_scopes(response)
        data = response.json()
        login = data.get("login")
        if not isinstance(login, str) or not login:
            raise GitHubAPIError("GitHub token validation returned an invalid user response.")
        return GitHubUser(login=login)

    async def get_repo(self, owner: str, repo: str) -> GitHubRepository:
        """Fetch repository metadata or raise a CLI-safe error."""
        response = await self._request("GET", f"/repos/{owner}/{repo}")
        if response.status_code == 404:
            raise GitHubAPIError(f"GitHub repository not found: {owner}/{repo}.")
        if response.status_code == 401:
            raise GitHubAPIError("GitHub token is invalid or expired.")
        if response.status_code >= 400:
            raise GitHubAPIError(
                f"Could not fetch GitHub repository {owner}/{repo}: HTTP {response.status_code}."
            )

        data = response.json()
        full_name = data.get("full_name")
        html_url = data.get("html_url")
        owner_data = data.get("owner")
        owner_login = owner_data.get("login") if isinstance(owner_data, dict) else owner
        repo_name = data.get("name")
        if not all(isinstance(value, str) and value for value in [full_name, html_url, repo_name]):
            raise GitHubAPIError(f"GitHub repository response was invalid: {owner}/{repo}.")
        return GitHubRepository(
            owner=owner_login if isinstance(owner_login, str) and owner_login else owner,
            repo=repo_name,
            full_name=full_name,
            html_url=html_url,
            # A note on a relay can't be taken back, so a missing flag counts as private.
            private=data.get("private") is not False,
        )

    async def fetch_recent_pull_requests(
        self,
        owner: str,
        repo: str,
        since: datetime,
    ) -> list[dict[str, Any]]:
        """Fetch pull requests opened since a point in time."""
        response = await self._request(
            "GET",
            f"/repos/{owner}/{repo}/pulls",
            params={
                "state": "all",
                "sort": "created",
                "direction": "desc",
                "per_page": "100",
            },
        )
        self._raise_for_fetch_error(response, owner, repo, "pull requests")
        since = _as_utc(since)
        return [
            item
            for item in _json_list(response)
            if _parse_github_datetime(item.get("created_at")) >= since
        ]

    async def fetch_recent_releases(
        self,
        owner: str,
        repo: str,
        since: datetime,
    ) -> list[dict[str, Any]]:
        """Fetch releases published since a point in time, leaving out drafts."""
        response = await self._request(
            "GET",
            f"/repos/{owner}/{repo}/releases",
            params={"per_page": "100"},
        )
        self._raise_for_fetch_error(response, owner, repo, "releases")
        since = _as_utc(since)
        return [
            item
            for item in _json_list(response)
            if not item.get("draft")
            and _parse_github_datetime(item.get("published_at") or item.get("created_at")) >= since
        ]

    async def fetch_recent_issues(
        self,
        owner: str,
        repo: str,
        since: datetime,
    ) -> list[dict[str, Any]]:
        """Fetch non-PR issues opened since a point in time."""
        since = _as_utc(since)
        response = await self._request(
            "GET",
            f"/repos/{owner}/{repo}/issues",
            params={
                "state": "all",
                "since": since.isoformat().replace("+00:00", "Z"),
                "sort": "created",
                "direction": "desc",
                "per_page": "100",
            },
        )
        self._raise_for_fetch_error(response, owner, repo, "issues")
        return [
            item
            for item in _json_list(response)
            if "pull_request" not in item
            and _parse_github_datetime(item.get("created_at")) >= since
        ]

    async def fetch_most_discussed_pull_requests(
        self,
        owner: str,
        repo: str,
        start: date,
        end: date,
        limit: int,
    ) -> tuple[int, list[MergedPullRequest]]:
        """Count the pull requests merged in a period and fetch the most discussed ones."""
        response = await self._request(
            "GET",
            "/search/issues",
            params={
                "q": f"repo:{owner}/{repo} is:pr is:merged merged:{start}..{end}",
                "sort": "comments",
                "order": "desc",
                "per_page": str(limit),
            },
        )
        self._raise_for_fetch_error(response, owner, repo, "merged pull requests")
        items = _json_search_items(response)
        data = response.json()
        if data.get("incomplete_results"):
            raise GitHubAPIError(f"GitHub's search ran out of time for {owner}/{repo}. Try again.")
        numbers = [item["number"] for item in items if isinstance(item.get("number"), int)]
        total = data.get("total_count")
        if not isinstance(total, int) or len(numbers) != len(items):
            raise GitHubAPIError(f"GitHub search response was invalid: {owner}/{repo}.")

        slots = asyncio.Semaphore(MAX_CONCURRENT_REQUESTS)
        pull_requests = await asyncio.gather(
            *(self._fetch_merged_pull_request(owner, repo, number, slots) for number in numbers)
        )
        return total, sorted(pull_requests, key=lambda item: item.comments, reverse=True)

    async def _fetch_merged_pull_request(
        self,
        owner: str,
        repo: str,
        number: int,
        slots: asyncio.Semaphore,
    ) -> MergedPullRequest:
        # Search results leave out review comments, which are most of the discussion.
        async with slots:
            response = await self._request("GET", f"/repos/{owner}/{repo}/pulls/{number}")
        self._raise_for_fetch_error(response, owner, repo, f"pull request #{number}")
        data = response.json()
        try:
            return MergedPullRequest(
                number=number,
                title=str(data["title"]),
                url=str(data["html_url"]),
                comments=int(data["comments"]) + int(data["review_comments"]),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise GitHubAPIError(
                f"GitHub pull request response was invalid: {owner}/{repo}#{number}."
            ) from exc

    async def fetch_releases_between(
        self,
        owner: str,
        repo: str,
        start: date,
        end: date,
    ) -> list[PublishedRelease]:
        """Fetch the releases published in a period, newest first."""
        since = datetime.combine(start, time.min, tzinfo=UTC)
        releases = [
            PublishedRelease(
                name=str(item.get("name") or item.get("tag_name") or "release"),
                url=str(item.get("html_url")),
                published_on=_parse_github_datetime(item.get("published_at")).date(),
                prerelease=bool(item.get("prerelease")),
            )
            for item in await self.fetch_recent_releases(owner, repo, since)
        ]
        return sorted(
            (release for release in releases if release.published_on <= end),
            key=lambda release: release.published_on,
            reverse=True,
        )

    async def fetch_open_issues_by_labels(
        self,
        owner: str,
        repo: str,
        labels: list[str] | tuple[str, ...] | None = None,
    ) -> list[GitHubOpportunityIssue]:
        """Fetch open non-PR issues matching any of the requested labels."""
        normalized_labels = _normalize_labels(labels or DEFAULT_OPPORTUNITY_LABELS)
        if not normalized_labels:
            raise GitHubAPIError("At least one GitHub issue label is required.")

        label_results = await asyncio.gather(
            *(self._fetch_open_issue_search(owner, repo, label) for label in normalized_labels)
        )
        issues_by_url: dict[str, GitHubOpportunityIssue] = {}
        label_sets_by_url: dict[str, set[str]] = {}
        for issues in label_results:
            for issue in issues:
                existing = issues_by_url.setdefault(issue.url, issue)
                labels_for_issue = label_sets_by_url.setdefault(issue.url, set(existing.labels))
                labels_for_issue.update(issue.labels)

        return [
            GitHubOpportunityIssue(
                repo=issue.repo,
                number=issue.number,
                title=issue.title,
                url=issue.url,
                labels=tuple(sorted(label_sets_by_url[issue.url], key=str.casefold)),
            )
            for issue in sorted(issues_by_url.values(), key=lambda item: item.number)
        ]

    async def _fetch_open_issue_search(
        self,
        owner: str,
        repo: str,
        label: str,
    ) -> list[GitHubOpportunityIssue]:
        response = await self._request(
            "GET",
            "/search/issues",
            params={
                "q": f'repo:{owner}/{repo} is:issue is:open label:"{label}"',
                "sort": "updated",
                "order": "desc",
                "per_page": "100",
            },
        )
        if response.status_code == 401:
            raise GitHubAPIError("GitHub token is invalid or expired.")
        if response.status_code >= 400:
            raise GitHubAPIError(
                f"Could not search GitHub opportunities for {owner}/{repo}: HTTP "
                f"{response.status_code}."
            )
        return [
            _opportunity_from_search_item(f"{owner}/{repo}", item, label)
            for item in _json_search_items(response)
            if "pull_request" not in item
        ]

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
    ) -> httpx.Response:
        if not self.token:
            raise GitHubAPIError("GitHub token is missing. Run `nostr-dev github login`.")

        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self.token}",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        try:
            async with httpx.AsyncClient(
                base_url=self.base_url,
                headers=headers,
                timeout=self.timeout,
            ) as client:
                response = await client.request(method, path, params=params)
        except httpx.TimeoutException as exc:
            raise GitHubAPIError("GitHub API request timed out.") from exc
        except httpx.HTTPError as exc:
            raise GitHubAPIError("GitHub API request failed.") from exc

        self._check_rate_limit(response)
        return response

    def _raise_for_fetch_error(
        self,
        response: httpx.Response,
        owner: str,
        repo: str,
        resource: str,
    ) -> None:
        if response.status_code == 404:
            raise GitHubAPIError(f"GitHub repository not found: {owner}/{repo}.")
        if response.status_code == 401:
            raise GitHubAPIError("GitHub token is invalid or expired.")
        if response.status_code >= 400:
            raise GitHubAPIError(
                f"Could not fetch GitHub {resource} for {owner}/{repo}: HTTP "
                f"{response.status_code}."
            )

    def _check_rate_limit(self, response: httpx.Response) -> None:
        remaining = _parse_int_header(response, "X-RateLimit-Remaining")
        reset = _parse_int_header(response, "X-RateLimit-Reset")
        if response.status_code == 403 and remaining == 0:
            raise GitHubRateLimitError(
                f"GitHub API rate limit exceeded. Try again after {_format_reset_time(reset)}."
            )
        if remaining is not None and remaining <= LOW_RATE_LIMIT_THRESHOLD:
            logger.warning(
                "github_rate_limit_low",
                remaining=remaining,
                reset_at=_format_reset_time(reset),
            )

    def _validate_scopes(self, response: httpx.Response) -> None:
        scopes_header = response.headers.get("X-OAuth-Scopes")
        if scopes_header is None or not scopes_header.strip():
            return
        scopes = {scope.strip() for scope in scopes_header.split(",") if scope.strip()}
        if scopes.isdisjoint({"repo", "public_repo"}):
            raise GitHubAPIError(
                "GitHub token is missing required repository access scope "
                "(`repo` or `public_repo`)."
            )


def _parse_int_header(response: httpx.Response, header_name: str) -> int | None:
    value = response.headers.get(header_name)
    if value is None:
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _format_reset_time(reset_timestamp: int | None) -> str:
    if reset_timestamp is None:
        return "the reset time reported by GitHub"
    return datetime.fromtimestamp(reset_timestamp, tz=UTC).isoformat(timespec="seconds")


def _json_list(response: httpx.Response) -> list[dict[str, Any]]:
    data = response.json()
    if not isinstance(data, list):
        raise GitHubAPIError("GitHub API returned an invalid list response.")
    return [item for item in data if isinstance(item, dict)]


def _json_search_items(response: httpx.Response) -> list[dict[str, Any]]:
    data = response.json()
    if not isinstance(data, dict):
        raise GitHubAPIError("GitHub API returned an invalid search response.")
    items = data.get("items")
    if not isinstance(items, list):
        raise GitHubAPIError("GitHub API returned an invalid search items response.")
    return [item for item in items if isinstance(item, dict)]


def _opportunity_from_search_item(
    repo: str,
    item: dict[str, Any],
    requested_label: str,
) -> GitHubOpportunityIssue:
    number = item.get("number")
    title = item.get("title")
    url = item.get("html_url")
    if not isinstance(number, int) or not isinstance(title, str) or not isinstance(url, str):
        raise GitHubAPIError(f"GitHub opportunity response was invalid: {repo}.")

    item_labels = _label_names(item)
    requested_label_lower = requested_label.casefold()
    matched_labels = tuple(
        label for label in item_labels if label.casefold() == requested_label_lower
    )
    if not matched_labels:
        matched_labels = (requested_label,)

    return GitHubOpportunityIssue(
        repo=repo,
        number=number,
        title=title,
        url=url,
        labels=matched_labels,
    )


def _label_names(item: dict[str, Any]) -> tuple[str, ...]:
    labels = item.get("labels")
    if not isinstance(labels, list):
        return ()
    names: list[str] = []
    for label in labels:
        if isinstance(label, dict):
            name = label.get("name")
            if isinstance(name, str) and name:
                names.append(name)
    return tuple(names)


def _normalize_labels(labels: list[str] | tuple[str, ...]) -> tuple[str, ...]:
    normalized: list[str] = []
    seen: set[str] = set()
    for label in labels:
        stripped = label.strip()
        label_key = stripped.casefold()
        if stripped and label_key not in seen:
            normalized.append(stripped)
            seen.add(label_key)
    return tuple(normalized)


def _parse_github_datetime(value: object) -> datetime:
    if not isinstance(value, str) or not value:
        return datetime.min.replace(tzinfo=UTC)
    try:
        return _as_utc(datetime.fromisoformat(value.replace("Z", "+00:00")))
    except ValueError:
        return datetime.min.replace(tzinfo=UTC)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
