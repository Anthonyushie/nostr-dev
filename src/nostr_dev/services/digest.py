"""Markdown digest of GitHub activity."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from urllib.parse import quote_plus

from nostr_dev.services.github import MergedPullRequest, PublishedRelease
from nostr_dev.utils.text import single_line

CODE_SPAN = re.compile(r"(`[^`]+`)")
# Many meetups publish agendas with Jekyll. Even inside code, it runs "{{" and "{%" as templates,
# and "]:" can make it drop the whole line as a link definition.
JEKYLL_SYNTAX = re.compile(r"\{[{%]|\]:")
# Underscores inside a word, as in snake_case, are already plain text. Jekyll also needs "|"
# escaped, or it turns the line into a table.
MARKDOWN_SYNTAX = re.compile(r"[\\`*\[\]<|]|(?<=\]):|(?<![^\W_])_|_(?![^\W_])")
HTML_ENTITY_START = re.compile(r"&(?=#?\w+;)")


@dataclass(frozen=True)
class RepoDigest:
    """What one repository merged and released in a period."""

    full_name: str
    merged_count: int
    pull_requests: list[MergedPullRequest]
    releases: list[PublishedRelease]


def render_digest(repos: list[RepoDigest], start: date, end: date) -> str:
    """Render repository activity as Markdown that can be pasted into a meetup agenda."""
    sections = [f"# GitHub digest: {_format_day(start)} to {_format_day(end)}"]

    repos_with_merges = [repo for repo in repos if repo.pull_requests]
    if repos_with_merges:
        sections.append("## Pull requests")
    for repo in repos_with_merges:
        sections.append(f"### [{repo.full_name}](https://github.com/{repo.full_name})")
        sections.append(_merged_summary(repo, start, end))
        sections.append("\n".join(_pull_request_line(item) for item in repo.pull_requests))

    release_lines = [_release_line(repo, release) for repo in repos for release in repo.releases]
    if release_lines:
        sections.append("## New releases")
        sections.append("\n".join(release_lines))

    return "\n\n".join(sections) + "\n"


def _merged_summary(repo: RepoDigest, start: date, end: date) -> str:
    query = quote_plus(f"is:pr is:merged merged:{start}..{end} sort:comments-desc")
    merged = f"[{repo.merged_count} merged](https://github.com/{repo.full_name}/pulls?q={query})"
    shown = len(repo.pull_requests)
    return f"{merged}:" if shown >= repo.merged_count else f"Top {shown} of {merged}, by comments:"


def _pull_request_line(item: MergedPullRequest) -> str:
    comments = "1 comment" if item.comments == 1 else f"{item.comments} comments"
    return f"- [{_escape_markdown(item.title)}]({item.url}) (#{item.number}, {comments})"


def _release_line(repo: RepoDigest, release: PublishedRelease) -> str:
    details = [repo.full_name, _format_day(release.published_on)]
    if release.prerelease:
        details.append("pre-release")
    return f"- [{_escape_markdown(release.name)}]({release.url}) ({', '.join(details)})"


def _escape_markdown(text: str) -> str:
    parts = CODE_SPAN.split(single_line(text))
    return "".join(part if _is_safe_code(part) else _escape_plain_text(part) for part in parts)


def _is_safe_code(text: str) -> bool:
    return bool(CODE_SPAN.fullmatch(text)) and not JEKYLL_SYNTAX.search(text)


def _escape_plain_text(text: str) -> str:
    text = HTML_ENTITY_START.sub("&amp;", text)
    text = MARKDOWN_SYNTAX.sub(r"\\\g<0>", text)
    return text.replace("{", "&#123;")


def _format_day(day: date) -> str:
    return f"{day.day} {day:%B %Y}"
