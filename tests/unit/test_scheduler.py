from pathlib import Path
from threading import Thread

from apscheduler.schedulers.blocking import BlockingScheduler

from nostr_dev.services.scheduler import start_github_scheduler


def test_daemon_runs_a_sync_as_soon_as_it_starts(tmp_path: Path, monkeypatch) -> None:
    schedulers: list[BlockingScheduler] = []
    syncs: list[str] = []

    class RecordingScheduler(BlockingScheduler):
        def start(self, *args: object, **kwargs: object) -> None:
            schedulers.append(self)
            super().start(*args, **kwargs)

    def fake_sync() -> None:
        syncs.append("sync")
        schedulers[0].shutdown(wait=False)

    monkeypatch.setenv("NOSTR_DEV_DB_PATH", str(tmp_path / "db.sqlite"))
    monkeypatch.setattr("nostr_dev.services.scheduler.BlockingScheduler", RecordingScheduler)
    monkeypatch.setattr("nostr_dev.commands.github.run_scheduled_sync", fake_sync)

    daemon = Thread(target=start_github_scheduler, daemon=True)
    daemon.start()
    daemon.join(timeout=10)

    assert syncs == ["sync"]
