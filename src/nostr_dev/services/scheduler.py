"""Scheduler setup for recurring nostr-dev jobs."""

from __future__ import annotations

from datetime import UTC, datetime

from apscheduler.jobstores.sqlalchemy import SQLAlchemyJobStore
from apscheduler.schedulers.blocking import BlockingScheduler

from nostr_dev.config import load_config


def start_github_scheduler() -> None:
    """Run the GitHub sync scheduler until interrupted."""
    config = load_config()
    db_url = f"sqlite:///{config.db_path.expanduser().resolve().as_posix()}"
    scheduler = BlockingScheduler(jobstores={"default": SQLAlchemyJobStore(url=db_url)})
    scheduler.add_job(
        "nostr_dev.commands.github:run_scheduled_sync",
        "interval",
        seconds=config.sync_interval_seconds,
        id="github-sync",
        replace_existing=True,
        next_run_time=datetime.now(UTC),
        coalesce=True,
        misfire_grace_time=None,
    )
    scheduler.start()
