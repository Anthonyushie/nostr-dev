# nostr-dev

[![CI](https://github.com/Anthonyushie/nostr-dev/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Anthonyushie/nostr-dev/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/nostr-dev)](https://pypi.org/project/nostr-dev/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](https://github.com/Anthonyushie/nostr-dev/blob/main/LICENSE)

```text
                 __             __        
  ___  ___  ___ / /____________/ /__ _  __
 / _ \/ _ \(_-</ __/ __/___/ _  / -_) |/ /
/_//_/\___/___/\__/_/      \_,_/\__/|___/ 
```

Command-line tools for developers who work with Nostr and GitHub:

- **Nostr:** manage a key, check relays, publish notes, and query events.
- **GitHub to Nostr:** watch repositories, and publish their new pull requests, issues, and releases
  as notes.
- **Meetup agendas:** list what repositories merged and released as Markdown, most discussed first.

Keys and tokens stay on your computer, in the OS keychain where there is one. Activity from private
repositories is never published.

## Install

Install from PyPI with `uv`:

```sh
uv tool install nostr-dev
nostr-dev --help
```

Or run it without a permanent install:

```sh
uvx nostr-dev --help
```

Or with `pipx`:

```sh
pipx install nostr-dev
nostr-dev --help
```

`nostr-dev` requires Python 3.12 or newer. If `pipx` uses an older default Python, point it
at a newer one explicitly:

```sh
pipx install --python python3.12 nostr-dev
```

From a local checkout for development:

```sh
uv sync
uv run nostr-dev --help
```

## Architecture

```text
                 +---------------------------+
                 |        nostr-dev CLI      |
                 | Typer + Rich command UX   |
                 +-------------+-------------+
                               |
        +----------------------+----------------------+
        |                                             |
+-------v--------+                           +--------v-------+
| Local SQLite   |                           | SecretStore    |
| SQLModel       |                           | keyring first  |
| Alembic-ready  |                           | encrypted file |
+-------+--------+                           +--------+-------+
        |                                             |
        |                                             |
+-------v--------+       +--------------------+--------v-------+
| GitHub service |       | Nostr services     | RelayPool      |
| httpx API      |       | key/event/filter   | publish/query  |
| rate-limit UX  |       | builders           | nostr-sdk      |
+-------+--------+       +---------+----------+--------+-------+
        |                          |                   |
        v                          v                   v
   api.github.com             NIP-01 events       Nostr relays
```

## Command Reference

| Command | Purpose |
| --- | --- |
| `nostr-dev --version` | Print the installed version. |
| `nostr-dev --verbose` | Raise terminal log level to INFO. |
| `nostr-dev --debug` | Raise log level to DEBUG and show full tracebacks for unexpected errors. |
| `nostr-dev keygen [--show-secret] [--force]` | Generate a Nostr keypair, store the nsec in SecretStore, and store only npub metadata in SQLite. |
| `nostr-dev import [NSEC] [--force]` | Import an nsec from an argument or stdin. |
| `nostr-dev whoami` | Show the active npub. |
| `nostr-dev relay add URL` | Add a `wss://` relay, or a `ws://` relay on this computer. |
| `nostr-dev relay list` | List configured relays. |
| `nostr-dev relay ping [URL] [--timeout SECONDS]` | Ping one relay or all active relays and record latency. |
| `nostr-dev relay remove URL [--yes]` | Remove a relay. |
| `nostr-dev publish "CONTENT" [--timeout SECONDS]` | Publish a NIP-01 kind:1 note to all active relays. |
| `nostr-dev events [--author NPUB] [--kind K] [--limit N] [--timeout SECONDS]` | Query active relays and print matching events. |
| `nostr-dev github login` | Validate and store a GitHub PAT. Reads `GITHUB_TOKEN` when set. |
| `nostr-dev github watch OWNER/REPO` | Validate and watch a GitHub repository. |
| `nostr-dev github list` | List watched repositories. |
| `nostr-dev github sync` | Fetch PRs, releases, and issues opened since you started watching, save new events, and publish them to Nostr when relays and a key are configured. Private repos are never published. |
| `nostr-dev github inbox [--all]` | Show locally stored GitHub events, unpublished by default. |
| `nostr-dev github opportunities [--label LABEL] [--repo OWNER/REPO]` | Live query for labeled open issues across watched repos. Does not publish or store notifications. |
| `nostr-dev github digest [--since DATE] [--until DATE] [--repo OWNER/REPO] [--limit N] [--output FILE]` | List merged pull requests and new releases as Markdown, for a meetup agenda. Does not publish anything. |
| `nostr-dev github daemon` | Run scheduled GitHub sync using APScheduler and the configured sync interval. |

## Walkthrough

### Nostr toolkit

```console
$ nostr-dev keygen
Generated Nostr key:
npub1vwpkjqgdl6k6autnc7wmfdmmuf9

$ nostr-dev relay add wss://relay.damus.io
Added relay: wss://relay.damus.io

$ nostr-dev relay add wss://relay.primal.net
Added relay: wss://relay.primal.net

$ nostr-dev relay ping
                 Relay Ping
+-------------------------------------------+
| Relay                  | Status | Latency |
|------------------------+--------+---------|
| wss://relay.damus.io   | Online | 420 ms  |
| wss://relay.primal.net | Online | 515 ms  |
+-------------------------------------------+

$ nostr-dev publish "hello nostr, testing nostr-dev"
Event ID: a9368a716899e4c0de7cabdc359af05bde99bdf89034cfae263c9fbbc5aef4a8
2/2 relays confirmed
               Publish Results
+--------------------------------------------+
| Relay                  | Status   | Reason |
|------------------------+----------+--------|
| wss://relay.damus.io   | accepted | -      |
| wss://relay.primal.net | accepted | -      |
+--------------------------------------------+

$ nostr-dev events --author npub1vwpkjqgdl6k6autnc7wmfdmmuf9 --kind 1 --limit 5
                                 Nostr Events
+-----------------------------------------------------------------------------+
| Author                | Kind | Created               | Content              |
|-----------------------+------+-----------------------+----------------------|
| npub1vwpkjqgdl6k6aut… | 1    | 2026-07-11T22:02:38+… | hello nostr, testing |
|                       |      |                       | nostr-dev            |
+-----------------------------------------------------------------------------+
```

### GitHub workflows

`github login` asks for a GitHub personal access token. A
[fine-grained token](https://github.com/settings/personal-access-tokens) that only reads public
repositories is enough, unless you want to watch private ones.

```console
$ nostr-dev github login
GitHub personal access token:
Authenticated as octocat

$ nostr-dev github watch bitcoin/bitcoin
Watching bitcoin/bitcoin

$ nostr-dev github watch rust-nostr/nostr
Watching rust-nostr/nostr
```

`github sync` covers what is opened or released after you start watching, so the first run usually
finds nothing. A day later:

```console
$ nostr-dev github sync
2 new events found, 2 published to Nostr

$ nostr-dev github inbox --all
                                GitHub Inbox
+-----------------------------------------------------------------------------+
| Repo            | Type         | Title                     | Published | Created |
|-----------------+--------------+---------------------------+-----------+---------|
| bitcoin/bitcoin | pull_request | PR #35120 Improve package | yes       | 2026-… |
| rust-nostr/nostr| release      | Release v1.0.0            | yes       | 2026-… |
+-----------------------------------------------------------------------------+

$ nostr-dev github opportunities
                 GitHub Opportunities: bitcoin/bitcoin
+-----------------------------------------------------------------------------+
| Issue | Title                         | Label            | URL                  |
|-------+-------------------------------+------------------+----------------------|
| #315  | Add focused relay smoke tests | good first issue | https://github.com/… |
+-----------------------------------------------------------------------------+

$ nostr-dev github opportunities --repo rust-nostr/nostr --label "help wanted"
                 GitHub Opportunities: rust-nostr/nostr
+-----------------------------------------------------------------------------+
| Issue | Title                         | Label       | URL                  |
|-------+-------------------------------+-------------+----------------------|
| #42   | Improve subscription examples | help wanted | https://github.com/… |
+-----------------------------------------------------------------------------+
```

Run recurring GitHub sync as a long-lived process:

```sh
nostr-dev github daemon
```

The daemon syncs once on startup, then every `NOSTR_DEV_SYNC_INTERVAL_SECONDS`. It stores
scheduler jobs in the same SQLite database.

On a server without an OS keychain, set `NOSTR_DEV_SECRETS_PASSPHRASE` so the daemon can unlock
the encrypted secrets file without a prompt.

### Build a meetup agenda

`github digest` lists what your watched repositories merged and released, with the most discussed
pull requests first. It gives meetups like BitDevs a first draft of the agenda to edit:

```console
$ nostr-dev github digest --repo lightningnetwork/lnd --since 2026-11-24 --output agenda.md
Reading lightningnetwork/lnd...
Wrote agenda.md
```

```markdown
# GitHub digest: 24 November 2026 to 24 December 2026

## Pull requests

### [lightningnetwork/lnd](https://github.com/lightningnetwork/lnd)

Top 10 of [155 merged](https://github.com/lightningnetwork/lnd/pulls?q=...), by comments:

- [Remote signer: harden signing and stream lifecycle](https://github.com/lightningnetwork/lnd/pull/11529) (#11529, 174 comments)
- [\[1/3\] aux revocation: add deterministic HTLCs](https://github.com/lightningnetwork/lnd/pull/11094) (#11094, 112 comments)
- ...
```

- It covers the last 30 days unless you set `--since` and `--until`. Dates are in UTC, and both days
  are included.
- `--repo` covers a repository without watching it. Repeat it for more than one.
- Comment counts include review comments.
- Private repositories are left out.
- `--output` never replaces an existing file. On Windows, use it instead of `>`, which can garble
  symbols in titles.
- Only each repository's latest 100 releases are checked, so a digest of a period long ago can miss
  some.

## Configuration

`nostr-dev` reads non-secret config from environment variables prefixed with
`NOSTR_DEV_` and from `~/.nostr-dev/config.toml`. Environment variables win.

Useful variables:

| Variable | Purpose |
| --- | --- |
| `GITHUB_TOKEN` | Optional PAT source for `nostr-dev github login`. |
| `NOSTR_DEV_DB_PATH` | Override the SQLite database path. |
| `NOSTR_DEV_GITHUB_API_BASE_URL` | Override the GitHub API base URL. |
| `NOSTR_DEV_SYNC_INTERVAL_SECONDS` | Scheduler interval for `github daemon`. |
| `NOSTR_DEV_MAX_NOTES_PER_REPO` | Most notes one sync publishes per repository. Defaults to 20; the rest stay in the inbox. |
| `NOSTR_DEV_OPPORTUNITY_LABELS` | Default labels for `github opportunities`. |
| `NOSTR_DEV_SECRET_BACKEND` | Force `keyring` or `file` secret storage. |
| `NOSTR_DEV_SECRETS_PASSPHRASE` | Unlock the encrypted secrets file without a prompt. |

## Testing

Default tests need no setup. They include an end-to-end run against a local relay that starts
inside the test:

```sh
uv run pytest
uv run ruff check .
uv run mypy src
```

Integration tests run against nostr-rs-relay and require Docker:

```sh
docker compose up -d
uv run pytest -m integration
```

The local relay is exposed at `ws://127.0.0.1:7777`. Override it with
`NOSTR_DEV_INTEGRATION_RELAY_URL`, or use it from the CLI with
`nostr-dev relay add ws://127.0.0.1:7777`.

## Security Notes

- Secret values are never logged intentionally.
- `nostr-dev keygen` and `nostr-dev import` store nsec values in SecretStore, not SQLite.
- `nostr-dev whoami`, `publish`, `events`, GitHub commands, and sync output never print nsec
  values.
- `nostr-dev keygen --show-secret` is the only command path that prints a newly generated
  nsec, and it asks for confirmation first.
- GitHub PATs are read from `GITHUB_TOKEN` or an interactive prompt, validated, then stored
  in SecretStore.
- The OS keychain backend is preferred. The encrypted-file backend is a compatibility
  fallback protected by a passphrase-derived Fernet key. It is best-effort local protection,
  not HSM-grade storage.
- Relay publishing is public by design. Do not publish sensitive content to Nostr relays.
- `github sync` checks each repository's visibility before publishing. Activity from private
  repositories stays in the local inbox, and draft releases are skipped.
- `NOSTR_DEV_SECRETS_PASSPHRASE` is only as safe as the place you set it. Prefer the OS keychain
  where there is one.

## Non-Goals

- Multi-identity workflows. The MVP assumes a single active key.
- NIP-65 relay discovery.
- A web UI.
- HSM-grade secret storage for the encrypted-file backend.
- Running a production Nostr relay.
- Replacing GitHub notification systems; sync is intentionally small and explicit.

## License

`nostr-dev` is released under the [MIT License](https://github.com/Anthonyushie/nostr-dev/blob/main/LICENSE).
