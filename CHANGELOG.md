# Changelog

All notable changes to this project will be documented here.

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
