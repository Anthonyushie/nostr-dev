"""GitHub authentication and repo watching commands."""

from __future__ import annotations

import asyncio
import getpass
import os
from datetime import UTC, datetime
from typing import Annotated, cast

import structlog
import typer
from rich.console import Console
from rich.table import Table
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlmodel import Session, col, select

from nostr_dev.commands.common import handle_command_errors, managed_session
from nostr_dev.config import load_config
from nostr_dev.exceptions import ConfigError, GitHubAPIError, SecretStoreError
from nostr_dev.models import GitHubEvent, Key, Notification, Relay, WatchedRepo
from nostr_dev.secrets import get_secret_store
from nostr_dev.services.github import (
    GITHUB_TOKEN_SECRET_KEY,
    GitHubClient,
    GitHubOpportunityIssue,
    GitHubRepository,
    GitHubUser,
)
from nostr_dev.services.mapper import (
    github_event_to_nostr_payload,
    issue_to_event,
    pull_request_to_event,
    release_to_event,
)
from nostr_dev.services.nostr import build_text_note_event
from nostr_dev.services.relay import PublishStatus, RelayPool
from nostr_dev.services.scheduler import start_github_scheduler

github_app = typer.Typer(
    help="Manage GitHub authentication and watched repositories.",
    no_args_is_help=True,
)
console = Console()
_managed_session = managed_session
logger = structlog.get_logger(__name__)


class SyncSummary:
    """Summary of a GitHub sync run."""

    def __init__(self) -> None:
        self.new_events = 0
        self.published = 0
        self.failed_repos: list[str] = []


class OpportunitiesSummary:
    """Summary of a live GitHub opportunities query."""

    def __init__(self) -> None:
        self.issues: list[GitHubOpportunityIssue] = []
        self.failed_repos: list[str] = []


@github_app.command("login")
@handle_command_errors
def login() -> None:
    """Validate and store a GitHub personal access token."""
    token = _read_token()
    user = asyncio.run(_validate_token(token))
    get_secret_store().set(GITHUB_TOKEN_SECRET_KEY, token)
    console.print(f"Authenticated as {user.login}", style="green")


@github_app.command("watch")
@handle_command_errors
def watch(
    repo_slug: str = typer.Argument(..., help="Repository to watch, in owner/repo form."),
) -> None:
    """Watch a GitHub repository."""
    owner, repo = _parse_repo_slug(repo_slug)
    token = _get_stored_token()
    repository = asyncio.run(_fetch_repo(token, owner, repo))
    with _managed_session() as session:
        watched_repo = WatchedRepo(
            owner=repository.owner,
            repo=repository.repo,
            created_at=datetime.now(UTC),
        )
        session.add(watched_repo)
        try:
            session.commit()
        except IntegrityError as exc:
            session.rollback()
            raise ConfigError(f"Already watching repository: {repository.full_name}.") from exc
        except SQLAlchemyError as exc:
            session.rollback()
            raise ConfigError("Could not save watched repository.") from exc
    console.print(f"Watching {repository.full_name}", style="green")


@github_app.command("list")
@handle_command_errors
def list_watched_repos() -> None:
    """List watched GitHub repositories."""
    with _managed_session() as session:
        repos = _list_watched_repos(session)
    _print_watched_repos(repos)


@github_app.command("sync")
@handle_command_errors
def sync() -> None:
    """Fetch watched GitHub activity and publish new events to Nostr."""
    summary = asyncio.run(_run_sync())
    _print_sync_summary(summary)


@github_app.command("inbox")
@handle_command_errors
def inbox(
    show_all: bool = typer.Option(
        False,
        "--all",
        help="Show all GitHub events, including events already published to Nostr.",
    ),
) -> None:
    """Show the local GitHub event inbox."""
    with _managed_session() as session:
        events = _list_github_events(session, unpublished_only=not show_all)
    _print_inbox(events)


@github_app.command("opportunities")
@handle_command_errors
def opportunities(
    labels: Annotated[
        list[str] | None,
        typer.Option(
            "--label",
            "-l",
            help=(
                "Live issue label to search for instead of configured defaults. "
                "Repeat to include multiple labels."
            ),
        ),
    ] = None,
    repo_slug: Annotated[
        str | None,
        typer.Option(
            "--repo",
            "-r",
            help="Scope the live opportunities query to one watched owner/repo.",
        ),
    ] = None,
) -> None:
    """Live query for labeled open issues; does not publish or store notifications."""
    selected_labels = _selected_opportunity_labels(labels)
    token = _get_stored_token()
    with _managed_session() as session:
        watched_repos = _select_opportunity_repos(session, repo_slug)
    summary = asyncio.run(_run_opportunities(token, watched_repos, selected_labels))
    _print_opportunities(summary)


@github_app.command("daemon")
@handle_command_errors
def daemon() -> None:
    """Run scheduled GitHub sync as a long-lived process."""
    start_github_scheduler()


async def _validate_token(token: str) -> GitHubUser:
    config = load_config()
    return await GitHubClient(token, base_url=config.github_api_base_url).validate_token()


async def _fetch_repo(token: str, owner: str, repo: str) -> GitHubRepository:
    config = load_config()
    return await GitHubClient(token, base_url=config.github_api_base_url).get_repo(owner, repo)


def run_scheduled_sync() -> None:
    """Importable APScheduler target for recurring GitHub sync."""
    summary = asyncio.run(_run_sync())
    logger.info(
        "github_sync_completed",
        new_events=summary.new_events,
        published=summary.published,
        failed_repos=summary.failed_repos,
    )


async def _run_sync() -> SyncSummary:
    token = _get_stored_token()
    config = load_config()
    client = GitHubClient(token, base_url=config.github_api_base_url)
    summary = SyncSummary()

    with _managed_session() as session:
        watched_repos = _list_watched_repos(session)
        relay_urls = _active_relay_urls(session)
        nsec = _active_nsec(session)

        for watched_repo in watched_repos:
            repo_slug = f"{watched_repo.owner}/{watched_repo.repo}"
            since = _latest_event_timestamp(session, repo_slug) or watched_repo.created_at
            try:
                github_events = await _fetch_repo_events(client, watched_repo, since)
            except GitHubAPIError as exc:
                logger.warning("github_sync_repo_failed", repo=repo_slug, error=str(exc))
                summary.failed_repos.append(f"{repo_slug}: {exc}")
                continue

            for event in github_events:
                inserted_event = _insert_github_event(session, event)
                if inserted_event is None:
                    continue
                summary.new_events += 1

                if nsec is None or not relay_urls:
                    continue
                nostr_event_id = await _publish_github_event(inserted_event, nsec, relay_urls)
                if nostr_event_id is None:
                    continue
                inserted_event.published_to_nostr = True
                session.add(inserted_event)
                session.add(
                    Notification(
                        content=github_event_to_nostr_payload(inserted_event).content,
                        nostr_event_id=nostr_event_id,
                        github_event_id=inserted_event.id,
                    )
                )
                session.commit()
                summary.published += 1

    return summary


async def _fetch_repo_events(
    client: GitHubClient,
    watched_repo: WatchedRepo,
    since: datetime,
) -> list[GitHubEvent]:
    repo_slug = f"{watched_repo.owner}/{watched_repo.repo}"
    pull_requests, releases, issues = await asyncio.gather(
        client.fetch_recent_pull_requests(watched_repo.owner, watched_repo.repo, since),
        client.fetch_recent_releases(watched_repo.owner, watched_repo.repo, since),
        client.fetch_recent_issues(watched_repo.owner, watched_repo.repo, since),
    )
    try:
        return [
            *(pull_request_to_event(repo_slug, item) for item in pull_requests),
            *(release_to_event(repo_slug, item) for item in releases),
            *(issue_to_event(repo_slug, item) for item in issues),
        ]
    except ValueError as exc:
        raise GitHubAPIError(f"GitHub API returned an invalid event for {repo_slug}.") from exc


def _insert_github_event(session: Session, event: GitHubEvent) -> GitHubEvent | None:
    session.add(event)
    try:
        session.commit()
        session.refresh(event)
        return event
    except IntegrityError:
        session.rollback()
        return None
    except SQLAlchemyError as exc:
        session.rollback()
        raise ConfigError("Could not save GitHub event.") from exc


async def _publish_github_event(
    event: GitHubEvent,
    nsec: str,
    relay_urls: list[str],
) -> str | None:
    payload = github_event_to_nostr_payload(event)
    nostr_event = build_text_note_event(payload.content, payload.tags, nsec)
    results = await RelayPool(relay_urls).publish(nostr_event, relay_urls, 8.0)
    if not any(result.status is PublishStatus.ACCEPTED for result in results):
        return None
    return cast(str, nostr_event.id().to_hex())


async def _run_opportunities(
    token: str,
    watched_repos: list[WatchedRepo],
    labels: tuple[str, ...],
) -> OpportunitiesSummary:
    config = load_config()
    client = GitHubClient(token, base_url=config.github_api_base_url)
    summary = OpportunitiesSummary()
    results = await asyncio.gather(
        *(
            client.fetch_open_issues_by_labels(watched_repo.owner, watched_repo.repo, labels)
            for watched_repo in watched_repos
        ),
        return_exceptions=True,
    )
    for watched_repo, result in zip(watched_repos, results, strict=True):
        repo_slug = f"{watched_repo.owner}/{watched_repo.repo}"
        if isinstance(result, GitHubAPIError):
            logger.warning("github_opportunities_repo_failed", repo=repo_slug, error=str(result))
            summary.failed_repos.append(f"{repo_slug}: {result}")
            continue
        if isinstance(result, BaseException):
            logger.warning("github_opportunities_repo_failed", repo=repo_slug, error=str(result))
            summary.failed_repos.append(f"{repo_slug}: GitHub opportunities query failed.")
            continue
        summary.issues.extend(result)
    summary.issues.sort(key=lambda issue: (issue.repo.casefold(), issue.number))
    return summary


def _read_token() -> str:
    token = os.environ.get("GITHUB_TOKEN")
    if token is None:
        token = getpass.getpass("GitHub personal access token: ")
    token = token.strip()
    if not token:
        raise GitHubAPIError("GitHub token is required.")
    return token


def _get_stored_token() -> str:
    token = get_secret_store().get(GITHUB_TOKEN_SECRET_KEY)
    if token is None:
        raise SecretStoreError("No GitHub token found. Run `nostr-dev github login`.")
    return token


def _active_nsec(session: Session) -> str | None:
    key = session.exec(select(Key).order_by(col(Key.created_at).desc(), col(Key.id).desc())).first()
    if key is None:
        return None
    return get_secret_store().get(key.npub)


def _active_relay_urls(session: Session) -> list[str]:
    statement = select(Relay).where(Relay.is_active).order_by(col(Relay.url).asc())
    return [relay.url for relay in session.exec(statement).all()]


def _latest_event_timestamp(session: Session, repo_slug: str) -> datetime | None:
    statement = (
        select(GitHubEvent.created_at)
        .where(GitHubEvent.repo == repo_slug)
        .order_by(col(GitHubEvent.created_at).desc())
    )
    return session.exec(statement).first()


def _parse_repo_slug(repo_slug: str) -> tuple[str, str]:
    parts = repo_slug.strip().split("/")
    if len(parts) != 2 or not all(parts):
        raise ConfigError("Repository must be in owner/repo form.")
    return parts[0], parts[1]


def _selected_opportunity_labels(labels: list[str] | None) -> tuple[str, ...]:
    selected_labels = labels if labels else load_config().opportunity_labels
    normalized: list[str] = []
    seen: set[str] = set()
    for label in selected_labels:
        stripped = label.strip()
        label_key = stripped.casefold()
        if stripped and label_key not in seen:
            normalized.append(stripped)
            seen.add(label_key)
    if not normalized:
        raise ConfigError("At least one GitHub issue label is required.")
    return tuple(normalized)


def _select_opportunity_repos(session: Session, repo_slug: str | None) -> list[WatchedRepo]:
    watched_repos = _list_watched_repos(session)
    if not watched_repos:
        raise ConfigError(
            "No watched GitHub repositories. Run `nostr-dev github watch owner/repo`."
        )
    if repo_slug is None:
        return watched_repos

    owner, repo = _parse_repo_slug(repo_slug)
    scoped_repos = [
        watched_repo
        for watched_repo in watched_repos
        if watched_repo.owner.casefold() == owner.casefold()
        and watched_repo.repo.casefold() == repo.casefold()
    ]
    if not scoped_repos:
        raise ConfigError(f"Repository is not watched: {owner}/{repo}.")
    return scoped_repos


def _list_watched_repos(session: Session) -> list[WatchedRepo]:
    statement = select(WatchedRepo).order_by(
        col(WatchedRepo.owner).asc(),
        col(WatchedRepo.repo).asc(),
    )
    return list(session.exec(statement).all())


def _list_github_events(session: Session, *, unpublished_only: bool) -> list[GitHubEvent]:
    statement = select(GitHubEvent)
    if unpublished_only:
        statement = statement.where(col(GitHubEvent.published_to_nostr).is_(False))
    statement = statement.order_by(col(GitHubEvent.created_at).desc(), col(GitHubEvent.id).desc())
    return list(session.exec(statement).all())


def _print_watched_repos(repos: list[WatchedRepo]) -> None:
    table = Table(title="Watched GitHub Repositories")
    table.add_column("Repository", style="cyan")
    table.add_column("Created")
    for repo in repos:
        table.add_row(f"{repo.owner}/{repo.repo}", repo.created_at.isoformat(timespec="seconds"))
    console.print(table)


def _print_sync_summary(summary: SyncSummary) -> None:
    console.print(
        f"{summary.new_events} new events found, {summary.published} published to Nostr",
        style="green",
    )
    if summary.failed_repos:
        console.print("Repos with sync errors:", style="yellow")
        for failed_repo in summary.failed_repos:
            console.print(f"- {failed_repo}", style="yellow")


def _print_inbox(events: list[GitHubEvent]) -> None:
    table = Table(title="GitHub Inbox")
    table.add_column("Repo", style="cyan")
    table.add_column("Type")
    table.add_column("Title")
    table.add_column("Published")
    table.add_column("Created")
    for event in events:
        table.add_row(
            event.repo,
            event.event_type.value,
            event.title,
            "yes" if event.published_to_nostr else "no",
            event.created_at.isoformat(timespec="seconds"),
        )
    console.print(table)


def _print_opportunities(summary: OpportunitiesSummary) -> None:
    if not summary.issues:
        console.print("No opportunities found.", style="yellow")
    current_repo: str | None = None
    table: Table | None = None
    for issue in summary.issues:
        if issue.repo != current_repo:
            if table is not None:
                console.print(table)
            current_repo = issue.repo
            table = Table(title=f"GitHub Opportunities: {issue.repo}")
            table.add_column("Issue", style="cyan")
            table.add_column("Title")
            table.add_column("Label")
            table.add_column("URL")
        if table is not None:
            table.add_row(
                f"#{issue.number}",
                issue.title,
                ", ".join(issue.labels),
                issue.url,
            )
    if table is not None:
        console.print(table)

    if summary.failed_repos:
        console.print("Repos with opportunities query errors:", style="yellow")
        for failed_repo in summary.failed_repos:
            console.print(f"- {failed_repo}", style="yellow")
