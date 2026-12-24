import re
from datetime import date

import pytest
from markdown_it import MarkdownIt

from nostr_dev.services.digest import RepoDigest, render_digest
from nostr_dev.services.github import MergedPullRequest, PublishedRelease

START = date(2026, 11, 24)
END = date(2026, 12, 24)


def pull_request(title: str, *, number: int = 1, comments: int = 2) -> MergedPullRequest:
    url = f"https://github.com/octocat/hello-world/pull/{number}"
    return MergedPullRequest(number=number, title=title, url=url, comments=comments)


def rendered_line(title: str) -> str:
    repo = RepoDigest("octocat/hello-world", 1, [pull_request(title)], [])
    return render_digest([repo], START, END).splitlines()[-1]


def parsed_link(title: str) -> tuple[str, str]:
    """Return a pull request link's address and text as a reader sees them."""
    tokens = MarkdownIt().parse(rendered_line(title))[3].children or []
    assert [token.type for token in tokens if token.type == "html_inline"] == []
    assert [token.type for token in tokens].count("link_open") == 1
    end_of_link = [token.type for token in tokens].index("link_close")
    text = "".join(token.content for token in tokens[1:end_of_link])
    return str(tokens[0].attrs["href"]), text


def test_render_digest() -> None:
    lnd = RepoDigest(
        full_name="lightningnetwork/lnd",
        merged_count=155,
        pull_requests=[
            MergedPullRequest(
                number=11529,
                title="Remote signer: harden signing and stream lifecycle",
                url="https://github.com/lightningnetwork/lnd/pull/11529",
                comments=174,
            ),
            MergedPullRequest(
                number=11094,
                title="[1/3] aux revocation: add deterministic HTLCs",
                url="https://github.com/lightningnetwork/lnd/pull/11094",
                comments=1,
            ),
        ],
        releases=[],
    )
    tool = RepoDigest(
        full_name="octocat/tool",
        merged_count=1,
        pull_requests=[pull_request("Fix sync")],
        releases=[
            PublishedRelease(
                "v2.0.0-rc1", "https://github.com/octocat/tool/releases/tag/v2", END, True
            ),
            PublishedRelease(
                "v1.9.0", "https://github.com/octocat/tool/releases/tag/v1", START, False
            ),
        ],
    )

    markdown = render_digest([lnd, tool], START, END)

    query = "is%3Apr+is%3Amerged+merged%3A2026-11-24..2026-12-24+sort%3Acomments-desc"
    assert markdown == (
        "# GitHub digest: 24 November 2026 to 24 December 2026\n"
        "\n"
        "## Pull requests\n"
        "\n"
        "### [lightningnetwork/lnd](https://github.com/lightningnetwork/lnd)\n"
        "\n"
        f"Top 2 of [155 merged](https://github.com/lightningnetwork/lnd/pulls?q={query}), "
        "by comments:\n"
        "\n"
        "- [Remote signer: harden signing and stream lifecycle]"
        "(https://github.com/lightningnetwork/lnd/pull/11529) (#11529, 174 comments)\n"
        "- [\\[1/3\\] aux revocation: add deterministic HTLCs]"
        "(https://github.com/lightningnetwork/lnd/pull/11094) (#11094, 1 comment)\n"
        "\n"
        "### [octocat/tool](https://github.com/octocat/tool)\n"
        "\n"
        f"[1 merged](https://github.com/octocat/tool/pulls?q={query}):\n"
        "\n"
        "- [Fix sync](https://github.com/octocat/hello-world/pull/1) (#1, 2 comments)\n"
        "\n"
        "## New releases\n"
        "\n"
        "- [v2.0.0-rc1](https://github.com/octocat/tool/releases/tag/v2) "
        "(octocat/tool, 24 December 2026, pre-release)\n"
        "- [v1.9.0](https://github.com/octocat/tool/releases/tag/v1) "
        "(octocat/tool, 24 November 2026)\n"
    )


def test_render_digest_leaves_out_empty_sections() -> None:
    release = PublishedRelease(
        "v1.0.0", "https://github.com/octocat/tool/releases/tag/v1", END, False
    )

    markdown = render_digest([RepoDigest("octocat/tool", 0, [], [release])], START, END)

    assert "## Pull requests" not in markdown
    assert "## New releases" in markdown


@pytest.mark.parametrize(
    "title",
    [
        "[1/3] aux revocation: add deterministic HTLCs",
        "wallet: export replaces_txid and replaced_by_txid",
        "fix __init__ and *args* and _private_ names",
        "unbalanced ] bracket, [ bracket and ` backtick",
        "see [this](https://evil.example) and <https://evil.example>",
        '<img src=x onerror="alert(1)">',
        "net: fall back v2->v1 when a < b \\ c",
        "docs: escape &lt; and &#123; but not R&D or Q & A",
        "rpc: accept legacy | segwit",
        "ci: run on ${{ matrix.os }}",
    ],
)
def test_titles_are_shown_exactly_as_written(title: str) -> None:
    assert parsed_link(title) == ("https://github.com/octocat/hello-world/pull/1", title)


@pytest.mark.parametrize(
    "title",
    [
        "Warn on and add missing `[[noreturn]]` in `btck_*_create`",
        "refactor, key: move `CreateMuSig2{Nonce,PartialSig}` functions to `musig.{h,cpp}` module",
        "net_processing: remove m_wtxid_relay_peers",
    ],
)
def test_titles_keep_their_code_spans_and_snake_case(title: str) -> None:
    assert f"[{title}](" in rendered_line(title)
    assert parsed_link(title)[1] == title.replace("`", "")


@pytest.mark.parametrize(
    "title",
    [
        "ci: run on ${{ matrix.os }}",
        "ci: use `${{ matrix.os }}` and `{% include x %}`",
        "[wallet]: fix the balance",
        "types: annotate `names[0]: str`",
        "rpc: accept legacy | segwit",
    ],
)
def test_titles_cannot_break_a_jekyll_page(title: str) -> None:
    # Jekyll runs "{{" and "{%", drops lines that look like "[name]:" and makes "|" a table.
    assert not re.search(r"\{\{|\{%|\]:|(?<!\\)\|", rendered_line(title))
    assert parsed_link(title)[1] == title


def test_titles_lose_control_characters() -> None:
    _, text = parsed_link("escape \x1b]52;c;cm0=\x07codes\nand lines")

    assert text == "escape ]52;c;cm0=codes and lines"
