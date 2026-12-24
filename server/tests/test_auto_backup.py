"""Enzo backs itself up once a day (ADR 0124): when there is something new, a few kept, in a
process of its own, never filling the drive, and a failure is said."""

import asyncio
import os
import shutil
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import NamedTuple

import pytest

from enzo import auto_backup, backup, cli
from enzo.auto_backup import AFTER_START, EVERY, LOOK_AGAIN, RETRY, TELL_AFTER, AutoBackup
from enzo.brain import Message
from enzo.store.repository import Store

START = datetime.now(UTC)


@pytest.fixture
def folders(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, database_url: str) -> backup.Folders:
    found = backup.Folders(
        workspace=tmp_path / "Enzo", data=tmp_path / "data", config=tmp_path / "config"
    )
    for folder in (found.workspace, found.data, found.config):
        folder.mkdir()
    (found.workspace / "notes.md").write_text("packing list")
    monkeypatch.setattr(backup, "default_folder", lambda: tmp_path / "Enzo-backups")
    monkeypatch.setattr(cli, "_backup_folders", lambda: found)
    monkeypatch.setenv("ENZO_DATABASE_URL", database_url)
    return found


class Backups:
    """The worker with a stand-in for its command: it only leaves a file, as a backup does."""

    def __init__(self, store: Store, tmp_path: Path, script: str | None = None) -> None:
        self.folder = backup.automatic_folder()
        self.log = tmp_path / "ran"
        makes = (
            f"import pathlib as p; f=p.Path({str(self.folder)!r}); f.mkdir(parents=True,"
            f" exist_ok=True); r=p.Path({str(self.log)!r}); n=len(r.read_text()) if r.exists()"
            " else 0; r.write_text('x'*(n+1)); (f/f'enzo-2026-01-01-000{n}.tar.gz').write_text('')"
        )
        self.told: list[str] = []

        async def notify(_title: str, body: str) -> bool:
            self.told.append(body)
            return True

        self.worker = AutoBackup(
            store.engine, notify, command=(sys.executable, "-c", script or makes)
        )

    @property
    def ran(self) -> int:
        return len(self.log.read_text()) if self.log.exists() else 0

    async def at(self, now: datetime) -> int:
        await self.worker.tick(now)
        if self.worker._going is not None:
            await self.worker._going
        return self.ran


async def say(store: Store) -> None:
    chat = await store.create_conversation()
    await store.save_turn(chat, messages=[Message.user("hello")])


async def test_once_a_day_and_only_with_something_new(
    store: Store, folders: backup.Folders, tmp_path: Path
) -> None:
    b = Backups(store, tmp_path)
    await b.worker.recover(START)
    assert await b.at(START) == 0  # starting Enzo is not slowed down
    now = START + AFTER_START
    assert await b.at(now) == 0  # nothing was ever said here
    await say(store)
    now += LOOK_AGAIN
    assert await b.at(now) == 1
    assert await b.at(now + RETRY) == 1
    day = START + EVERY + RETRY
    assert await b.at(day) == 1  # a day later, and nothing new: the older ones stay
    newest = backup.newest_in(b.folder)
    assert newest is not None
    before = (START - timedelta(days=1)).timestamp()
    os.utime(newest, (before, before))
    assert await b.at(day + LOOK_AGAIN) == 2  # something was said since that one


async def test_it_is_no_reason_to_stay_on_but_is_not_cut_short(
    store: Store, folders: backup.Folders, tmp_path: Path
) -> None:
    await say(store)
    b = Backups(store, tmp_path, "import time; time.sleep(60)")
    assert await b.worker.next_due() is None
    await b.worker.tick(START)
    assert b.worker.busy()
    await asyncio.wait_for(b.worker.stop(), 10)  # Enzo closing ends it, and waits for it
    assert not b.worker.busy()


async def test_a_backup_that_keeps_failing_is_said_once(
    store: Store, folders: backup.Folders, tmp_path: Path
) -> None:
    await say(store)
    b = Backups(store, tmp_path, "import sys; sys.exit('✗ The drive is full.')")
    for n in range(TELL_AFTER + 3):
        assert b.told == [] if n < TELL_AFTER else [1]
        await b.at(START + n * RETRY)
    assert b.told == ["Enzo could not back itself up. The drive is full."]


def test_the_real_command_keeps_the_last_three_apart_from_the_users(
    folders: backup.Folders, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(os, "nice", lambda _by: 0)  # the tests go on in this process
    mine = tmp_path / "Enzo-backups" / "enzo-2026-01-01-0900.tar.gz"
    mine.parent.mkdir()
    mine.write_bytes(b"theirs")
    for _ in range(4):
        assert cli.main(["backup", "--automatic"]) == 0
    left = backup.automatic_folder() / ".enzo-backup-killed.part"  # of one that was killed
    left.write_bytes(b"half")
    assert cli.main(["backup", "--automatic"]) == 0
    names = [p.name for p in backup.automatic_folder().iterdir()]
    assert len([n for n in names if n.endswith(".tar.gz")]) == backup.KEEP_AUTOMATIC
    assert left.name not in names
    assert mine.read_bytes() == b"theirs"
    assert backup.automatic_folder().stat().st_mode & 0o777 == 0o700


def test_it_never_fills_the_drive(
    folders: backup.Folders, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class Usage(NamedTuple):
        total: int
        used: int
        free: int

    monkeypatch.setattr(os, "nice", lambda _by: 0)
    monkeypatch.setattr(shutil, "disk_usage", lambda _p: Usage(0, 0, 50 * 1024 * 1024))
    assert cli.main(["backup", "--automatic"]) == 1
    said = capsys.readouterr().err
    assert "this drive has 50.0 MB free" in said
    assert "enzo backup --to" in said
    assert backup.newest_in(backup.automatic_folder()) is None


@pytest.mark.parametrize(("value", "on"), [("off", False), ("0", False), ("on", True)])
def test_it_can_be_turned_off(monkeypatch: pytest.MonkeyPatch, value: str, *, on: bool) -> None:
    monkeypatch.setenv("ENZO_AUTO_BACKUP", value)
    assert auto_backup.enabled() is on
