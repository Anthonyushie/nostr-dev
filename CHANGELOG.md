# Changelog

All notable changes to this project will be documented here.

## Unreleased

### Added

- `github digest` lists the pull requests merged and the releases published in a period as Markdown,
  most discussed first. It is meant as a first draft for a meetup agenda.

### Fixed

- Log lines go to stderr, so they no longer mix with output that you redirect or pipe.
- Unexpected errors print one line. The full traceback goes to the log file, and to the terminal
  only with `--debug`.

## 1.1.0

Fresh installs of 1.0.0 stopped working when `nostr-sdk` 0.45 came out: `publish` failed and
`events` always came back empty. Upgrade to get both back.

### Security

- Activity from private repositories is no longer published to Nostr. It stays in the local inbox.
- Draft releases are no longer published.
- `events` strips control characters, so a note can't send escape codes to your terminal.

### Fixed

- `publish` and `events` work with `nostr-sdk` 0.45, and the version is now capped so the next
  breaking release can't do the same.
- `github daemon` syncs on startup and then on every interval. Before, it never synced at all.
- `github sync` publishes only what was opened or released since you started watching a repository.
  Before, one comment on an old issue could publish well over a hundred old items at once.
- Notes that no relay accepted are retried on later syncs for up to seven days.
- `events` reports relays it could not read, and fails when it could not read any.
- Square brackets in notes and GitHub titles are shown as written. Before, `[owner/repo]` vanished
  and `[/b]` crashed the command.
- `keygen --force` and `import --force` keep the old secret until the new one is stored.

### Added

- Published GitHub notes include a link to the pull request, issue, or release.
- `sync` publishes at most 20 notes per repository each run (`NOSTR_DEV_MAX_NOTES_PER_REPO`).
- `relay add` accepts `ws://` for local relays.
- `NOSTR_DEV_SECRETS_PASSPHRASE` unlocks the encrypted secrets file without a prompt, so the
  daemon can run on a server.
- Python 3.12 support, and an end-to-end test that runs against a real local relay.

## 1.0.0 - MVP

- Added live GitHub opportunity discovery with configurable labels:
  `nostr-dev github opportunities`.
- Added GitHub watch, sync, inbox, and daemon workflows for turning repository activity into
  local events and Nostr notes.
- Added optional Docker-backed integration tests against `nostr-rs-relay`.
- Added complete MVP documentation, command reference, architecture diagram, non-goals, and
  security notes.
- Verified local package entry point for isolated installs.

## 0.1.0 - Core Nostr toolkit

- Added Python 3.13 project scaffolding, CI, linting, typing, and pre-commit setup.
- Added config, structured logging, SQLite/SQLModel database setup, and Alembic migrations.
- Added secure key management with keyring and encrypted-file secret storage.
- Added Nostr key commands: `keygen`, `import`, and `whoami`.
- Added relay management: `relay add`, `relay list`, `relay ping`, and `relay remove`.
- Added note publishing and event querying: `publish` and `events`.
- Added centralized CLI error handling with `--verbose` and `--debug`.
