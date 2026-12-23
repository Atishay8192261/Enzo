"""`enzo backup` / `enzo restore` (EZ-02, ADR 0068): real database, folders and archives."""

import asyncio
import contextlib
import errno
import fcntl
import io
import json
import os
import secrets
import shutil
import signal
import stat
import subprocess
import sys
import tarfile
import threading
import time
from collections.abc import Iterator
from datetime import datetime
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path, PurePosixPath

import pytest
from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from enzo import backup, cli
from enzo.brain.models import Message
from enzo.deploy import move
from enzo.deploy.move import counts
from enzo.deploy.move import tool as move_tool
from enzo.goals.store import Goals
from enzo.library.store import Library
from enzo.memory.store import Memory
from enzo.paths import shown
from enzo.semantic import Off, SemanticIndex
from enzo.store.repository import Store
from enzo.store.schema import ChunkRow, NoteFileRow, NoteFolderRow
from tests.fakes import fake_key
from tests.pg import alembic_config, create_database, drop_database

#: Low-entropy, key-shaped: the redactor (and so the backup) treats it as a key.
BEARER = "Authorization: Bearer " + "0" * 16


@pytest.fixture
def database(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """Its own database: a restore replaces the whole schema."""
    name, url = create_database()
    try:
        command.upgrade(alembic_config(url), "head")
        monkeypatch.setenv("ENZO_DATABASE_URL", url)  # the system's pg_dump, not the bundled one
        yield url
    finally:
        drop_database(name)


@pytest.fixture
def folders(tmp_path: Path) -> backup.Folders:
    found = backup.Folders(
        workspace=tmp_path / "Enzo", data=tmp_path / "data", config=tmp_path / "config"
    )
    for folder in (found.workspace, found.data, found.config):
        folder.mkdir()
    return found


def fill(url: str, folders: backup.Folders) -> None:
    """A chat, a memory, a Library file, a kept long result, a picture, a playbook, settings, and
    what must never leave: the vault, the account index, a sign-in browser profile."""

    async def rows() -> None:
        store = Store.from_url(url)
        try:
            chat = await store.create_conversation(title="Trip to Lisbon")
            await store.save_turn(
                chat,
                messages=[Message.user("plan my zorbleflux trip"), Message.assistant("done")],
                origin="user",
            )
            await Memory(store.engine).remember("likes window seats", kind="preference")
            await Goals(store.engine).create("Run a 10k", steps=["Buy shoes"])
        finally:
            await store.close()

    asyncio.run(rows())
    (folders.workspace / "Documents").mkdir()
    (folders.workspace / "Documents" / "itinerary.md").write_text("Day 1: Alfama\n")
    (folders.data / "context" / "chat-1").mkdir(parents=True)
    (folders.data / "context" / "chat-1" / "abc.txt").write_text("a long result")
    (folders.data / "images").mkdir()
    (folders.data / "images" / "pic.png").write_bytes(b"\x89PNG fake")
    (folders.config / "skills").mkdir()
    (folders.config / "skills" / "sunday.md").write_text("# Sunday reset\n")
    (folders.config / "about.md").write_text("Call me Ati. Answer briefly.\n")
    (folders.config / "phone.json").write_text('{"server": "https://ntfy.sh"}\n')  # ADR 0083
    (folders.config / "brief.json").write_text('{"drafts": true, "drafted": []}\n')  # ADR 0082
    (folders.config / "memory.json").write_text('{"keep_sensitive_out": true}\n')  # ADR 0089
    # Never in a backup:
    (folders.config / "vault.json").write_text(json.dumps({"openai": fake_key("vault")}))
    (folders.config / "vault.key").write_text(fake_key("vaultkey"))
    (folders.config / "connections.json").write_text('{"openai": {"method": "api_key"}}')
    (folders.data / "browser").mkdir()
    (folders.data / "browser" / "Cookies").write_text("session cookie")


def chats(url: str) -> list[str]:
    async def read() -> list[str]:
        engine = create_async_engine(url, poolclass=NullPool)
        try:
            async with engine.connect() as conn:
                rows = await conn.execute(text("SELECT title FROM conversations ORDER BY title"))
                return [str(r[0]) for r in rows]
        finally:
            await engine.dispose()

    return asyncio.run(read())


def listed(folder: Path) -> list[str]:
    """What a folder holds, beside the lock backups take turns with."""
    return sorted(p.name for p in folder.iterdir() if p.name != backup.LOCK)


def names(archive: Path) -> set[str]:
    with tarfile.open(archive, "r:gz") as tar:
        return set(tar.getnames())


def wipe(folders: backup.Folders, url: str, *, keep_key: bool = True) -> None:
    """Empty folders and an empty (migrated) database: this computer's, so its backup key stays;
    with ``keep_key=False``, another machine."""
    for folder in (folders.workspace, folders.data, folders.config):
        for path in sorted(folder.rglob("*"), reverse=True):
            if keep_key and path == folders.config / backup.KEY_FILE:
                continue
            path.unlink() if path.is_file() else path.rmdir()

    async def empty() -> None:
        engine = create_async_engine(url, poolclass=NullPool)
        try:
            async with engine.begin() as conn:
                await conn.execute(text("DROP SCHEMA public CASCADE"))
                await conn.execute(text("CREATE SCHEMA public"))
        finally:
            await engine.dispose()

    asyncio.run(empty())
    command.upgrade(alembic_config(url), "head")


def test_a_database_from_before_memories_is_backed_up(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    """Updated, not started yet: the database is still the older Enzo's."""
    command.downgrade(alembic_config(database), "0003")
    made = backup.make(database, folders, to=tmp_path / "backups")
    assert made.counts == move.Counts(chats=0, memories=0, goals=0, scheduled=0)


def test_a_backup_comes_back_whole_on_an_empty_enzo(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    fill(database, folders)
    made = backup.make(database, folders, to=tmp_path / "backups")
    assert made.counts.chats == 1
    assert made.counts.memories == 1
    assert made.counts.goals == 1
    assert made.path.stat().st_mode & 0o777 == 0o600
    assert (tmp_path / "backups").stat().st_mode & 0o777 == 0o700
    assert made.words()[-1] == backup.ACCOUNTS_NOTE
    assert not any("Notes folders" in line for line in made.words())  # none granted: not said

    wipe(folders, database)
    assert chats(database) == []
    done = backup.restore(made.path, database, folders, ports=[])
    assert not any("Notes folders" in line for line in done.words())

    assert chats(database) == ["Trip to Lisbon"]
    assert counts(database) == made.counts
    assert done.safety is None
    assert (folders.workspace / "Documents" / "itinerary.md").read_text() == "Day 1: Alfama\n"
    assert (folders.data / "context" / "chat-1" / "abc.txt").read_text() == "a long result"
    assert (folders.data / "images" / "pic.png").read_bytes() == b"\x89PNG fake"
    assert (folders.config / "skills" / "sunday.md").read_text() == "# Sunday reset\n"
    assert (folders.config / "about.md").read_text() == "Call me Ati. Answer briefly.\n"
    assert (folders.config / "phone.json").read_text() == '{"server": "https://ntfy.sh"}\n'
    assert (folders.config / "brief.json").read_text() == '{"drafts": true, "drafted": []}\n'
    assert (folders.config / "memory.json").read_text() == '{"keep_sensitive_out": true}\n'
    assert done.files == 8


def test_backups_and_deploy_archives_leave_local_note_folders_behind(
    database: str, folders: backup.Folders, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (folders.workspace / "itinerary.md").write_text("Alfama is worth a visit.")

    async def index_sources() -> None:
        store = Store.from_url(database)
        try:
            index = SemanticIndex(store.engine, Off())
            library = Library(store.engine, folders.workspace, index=index)
            await library.keep("itinerary.md", origin="marked")
            await index.sync()
            async with async_sessionmaker(store.engine).begin() as session:
                grant = NoteFolderRow(path="/local-note-folder")
                session.add(grant)
                await session.flush()
                note = NoteFileRow(
                    folder_id=grant.id,
                    path="secret.md",
                    text="A note that stays on this machine.",
                    file_stamp="stamp",
                    file_digest="digest",
                )
                session.add(note)
                await session.flush()
                session.add(
                    ChunkRow(
                        key=f"note:{note.id}",
                        source="note",
                        part=0,
                        note_id=note.id,
                        text=note.text,
                        digest="digest",
                        happened_at=note.updated_at,
                    )
                )
        finally:
            await store.close()

    async def check_restored() -> None:
        store = Store.from_url(database)
        try:
            async with async_sessionmaker(store.engine)() as session:
                assert await session.scalar(select(NoteFolderRow.id)) is None
                assert await session.scalar(select(NoteFileRow.id)) is None
                assert await session.scalar(select(ChunkRow.id)) is None
            index = SemanticIndex(store.engine, Off())
            Library(store.engine, folders.workspace, index=index)
            await index.sync()
            [hit] = await index.find("Alfama", sources={"library"}, limit=2, mode="search")
            assert hit.text == "Alfama is worth a visit."
        finally:
            await store.close()

    asyncio.run(index_sources())
    monkeypatch.setenv("ENZO_WORKSPACE_DIR", str(folders.workspace))
    monkeypatch.setenv("ENZO_DATA_DIR", str(folders.data))
    with tarfile.open(fileobj=io.BytesIO(move.pack(database)), mode="r:gz") as archive:
        archive.extract(move.DUMP, tmp_path, filter="data")
    entries = subprocess.run(  # noqa: S603 - Postgres's own tool, fixed arguments
        [move_tool("pg_restore"), "--list", str(tmp_path / move.DUMP)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    for table in ("note_folders", "note_files", "chunks"):
        assert f"TABLE public {table} " in entries
        assert f"TABLE DATA public {table} " not in entries

    made = backup.make(database, folders, to=tmp_path / "backups")
    told = (
        "Notes folders are not in a backup: add the 1 folder again after a restore"
        " if you want Enzo to search it (enzo notes add FOLDER)."
    )
    assert made.words()[-2:] == [told, backup.ACCOUNTS_NOTE]  # said, so it is not a surprise
    wipe(folders, database)
    done = backup.restore(made.path, database, folders, ports=[])
    assert done.notes == 1
    assert (
        "Notes folders are not in a backup: add the 1 folder again"
        " if you want Enzo to search it (enzo notes add FOLDER)." in done.words()
    )
    asyncio.run(check_restored())


def test_settings_and_data_folders_a_restore_makes_are_private(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    """On a new machine the settings folder does not exist yet: it is made owner-only."""
    fill(database, folders)
    made = backup.make(database, folders, to=tmp_path / "backups")
    wipe(folders, database, keep_key=False)
    folders.config.rmdir()
    folders.data.rmdir()
    backup.restore(made.path, database, folders, ports=[], trust=True)
    for folder in (
        folders.config,
        folders.config / "skills",
        folders.data,
        folders.data / "context",
        folders.data / "context" / "chat-1",
        folders.data / "images",
    ):
        assert folder.stat().st_mode & 0o777 == 0o700, folder
    assert (folders.config / "about.md").stat().st_mode & 0o777 == 0o600


def test_keys_sign_ins_and_browser_cookies_are_never_in_a_backup(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    fill(database, folders)
    made = backup.make(database, folders, to=tmp_path / "backups")
    inside = names(made.path)
    assert backup.MANIFEST in inside
    assert backup.DUMP in inside
    for never in ("vault.json", "vault.key", "connections.json", "Cookies"):
        assert not any(name.endswith(never) for name in inside), never
    raw = made.path.read_bytes()
    with tarfile.open(made.path, "r:gz") as tar:
        everything = b"".join(
            f.read() for m in tar.getmembers() if (f := tar.extractfile(m)) is not None
        )
    for secret in (fake_key("vault"), fake_key("vaultkey"), "session cookie"):
        assert secret.encode() not in everything
        assert secret.encode() not in raw


def test_the_login_vault_is_never_in_a_backup(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    """ADR 0093: logins are added again after a restore, like accounts."""
    (folders.config / "logins.vault").write_text('{"format": 1, "logins": []}')
    (folders.config / "about.md").write_text("I like tea.\n")
    made = backup.make(database, folders, to=tmp_path / "backups")
    inside = names(made.path)
    assert "config/about.md" in inside  # the settings were backed up
    assert not any(name.endswith("logins.vault") for name in inside)
    assert "logins.vault" not in backup.CONFIG_PARTS


def test_a_setting_that_holds_a_key_is_left_out_and_said(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    (folders.config / "about.md").write_text(f"For the API use {BEARER}\n")
    made = backup.make(database, folders, to=tmp_path / "backups")
    assert "config/about.md" not in names(made.path)
    assert made.left_out == ["about.md"]
    assert "Left out about.md: it looks like it holds a key." in made.words()


def test_the_backup_folder_inside_the_enzo_folder_is_not_backed_up_into_itself(
    database: str, folders: backup.Folders
) -> None:
    (folders.workspace / "notes.txt").write_text("hello")
    first = backup.make(database, folders, to=folders.workspace / "Backups")
    second = backup.make(database, folders, to=folders.workspace / "Backups")
    assert first.path != second.path
    assert names(second.path) >= {"workspace/notes.txt"}
    assert not any("Backups" in name for name in names(second.path))


def test_keep_removes_only_older_backups_this_command_named(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    target = tmp_path / "backups"
    target.mkdir()
    mine = target / "holiday.tar.gz"
    mine.write_text("the user's own file")
    times = [datetime(2026, 12, 7, 9, m).astimezone() for m in (1, 2, 3)]
    made = [backup.make(database, folders, to=target, now=t) for t in times]
    last = backup.make(
        database, folders, to=target, keep=2, now=datetime(2026, 12, 7, 9, 4).astimezone()
    )
    left = listed(target)
    assert left == sorted([made[2].path.name, last.path.name, "holiday.tar.gz"])
    assert last.removed == [made[0].path, made[1].path]
    with pytest.raises(backup.BackupError, match="at least 1"):
        backup.make(database, folders, to=target, keep=0)


def test_restore_over_an_enzo_with_chats_needs_replace_and_backs_it_up_first(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    fill(database, folders)
    made = backup.make(database, folders, to=tmp_path / "backups")
    asyncio.run(_add_chat(database, "Newer chat"))

    with pytest.raises(backup.BackupError, match="--replace"):
        backup.restore(made.path, database, folders, ports=[])
    assert chats(database) == ["Newer chat", "Trip to Lisbon"]

    done = backup.restore(
        made.path, database, folders, replace=True, safety_to=tmp_path / "safety", ports=[]
    )
    assert chats(database) == ["Trip to Lisbon"]
    assert done.safety is not None
    assert done.safety.parent == (tmp_path / "safety").resolve()
    # The safety copy holds what was replaced, and restores like any backup.
    backup.restore(
        done.safety, database, folders, replace=True, safety_to=tmp_path / "s2", ports=[]
    )
    assert chats(database) == ["Newer chat", "Trip to Lisbon"]


def test_a_restore_goes_over_the_read_only_goals_file(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    """Enzo writes Goals.md read-only. A restore stopped there with the database already replaced
    and Memory.md not yet, so the next start forgot the very memory the restore brought back."""
    fill(database, folders)
    asyncio.run(_goals_file(database, folders.workspace))
    goals = folders.workspace / "Goals.md"
    assert goals.stat().st_mode & 0o777 == 0o400
    made = backup.make(database, folders, to=tmp_path / "backups")
    (folders.workspace / "Memory.md").write_text("newer")
    backup.restore(
        made.path, database, folders, replace=True, safety_to=tmp_path / "safety", ports=[]
    )
    assert "Run a 10k" in goals.read_text()


async def _goals_file(url: str, workspace: Path) -> None:
    store = Store.from_url(url)
    try:
        await Goals(store.engine, workspace).create("Learn the cello")
    finally:
        await store.close()


def test_no_room_for_the_files_leaves_the_database_and_the_files_as_they_were(
    database: str, folders: backup.Folders, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The files are all written beside their places before the database changes: a full disk
    halfway never leaves the backup's database with today's files."""
    fill(database, folders)
    made = backup.make(database, folders, to=tmp_path / "backups")
    asyncio.run(_add_chat(database, "Newer chat"))
    itinerary = folders.workspace / "Documents" / "itinerary.md"
    itinerary.write_text("Day 1: Belem\n")
    before = sorted(p for f in (folders.workspace, folders.data) for p in f.rglob("*"))
    real, left = shutil.copyfile, iter(range(3))

    def full(src: Path, dst: Path) -> object:
        if next(left, None) is None:
            raise OSError(errno.ENOSPC, "No space left on device")
        return real(src, dst)

    monkeypatch.setattr("enzo.backup.shutil.copyfile", full)
    with pytest.raises(backup.BackupError, match=r"No space left on device.*Nothing was restored"):
        backup.restore(
            made.path, database, folders, replace=True, safety_to=tmp_path / "safety", ports=[]
        )
    assert chats(database) == ["Newer chat", "Trip to Lisbon"]
    assert itinerary.read_text() == "Day 1: Belem\n"
    after = sorted(p for f in (folders.workspace, folders.data) for p in f.rglob("*"))
    assert after == before  # no half-written copy is left behind


#: Runs a restore in its own process and kills it (SIGKILL, as a power cut would) at one step.
_KILLED = """
import json, os, signal, subprocess, sys
from pathlib import Path
from enzo import backup

archive, url, workspace, data, config, safety, event, nth = sys.argv[1:]
left = int(nth)

def die(*_):
    os.kill(os.getpid(), signal.SIGKILL)

def hook(name, args):
    global left
    if name == event and any(word in str(args[0]) for word in (backup.STAGED, "psql")):
        left -= 1
        if left == 0:
            die()

def killed_with_psql_running(args, **options):
    options.pop("check")
    options.pop("capture_output")
    child = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **options)
    if "psql" in str(args[0]):
        die()
    child.wait()
    return child

if event == "psql is running":
    real = backup._load
    def load(*args):
        backup.subprocess.run = killed_with_psql_running
        real(*args)
    backup._load = load
else:
    sys.addaudithook(hook)
folders = backup.Folders(workspace=Path(workspace), data=Path(data), config=Path(config))
backup.restore(Path(archive), url, folders, replace=True, safety_to=Path(safety), ports=[])
"""


@pytest.mark.parametrize(
    ("event", "nth", "restored"),
    [
        ("open", 1, False),  # the first file, made and still empty
        ("open", 8, False),
        ("subprocess.Popen", 1, False),  # every file written, the database not touched
        ("psql is running", 0, True),  # psql goes on without the restore, and ends its work
        ("os.rename", 1, True),  # the database is in, no file moved yet
        ("os.rename", 4, True),
    ],
)
def test_a_restore_killed_at_any_step_is_whole_after_the_next_start(
    event: str,
    nth: int,
    restored: bool,
    database: str,
    folders: backup.Folders,
    tmp_path: Path,
) -> None:
    """The backup's database beside today's Memory.md reads as the user's own edits, and Enzo
    forgets what that file does not list. So whatever the moment, both are the backup's, or
    neither is."""
    fill(database, folders)
    memory = folders.workspace / "Memory.md"
    memory.write_text("the backup's")
    made = backup.make(database, folders, to=tmp_path / "backups")
    memory.write_text("today's")
    (folders.workspace / "Documents" / "itinerary.md").write_text("today's")
    asyncio.run(_add_chat(database, "Newer chat"))
    today = _whole(database, folders)
    where = [folders.workspace, folders.data, folders.config, tmp_path / "safety"]
    args = [made.path, database, *where, event, nth]
    done = subprocess.run(  # noqa: S603 - this test's own script
        [sys.executable, "-c", _KILLED, *map(str, args)], check=False
    )
    assert done.returncode == -signal.SIGKILL
    said = _settled(database, folders)
    assert said is not None
    assert ("finished it" in said) is restored
    found = _whole(database, folders)
    if restored:
        assert found[0] == ["Trip to Lisbon"]
        assert found[1]["Enzo/Memory.md"] == b"the backup's"
        assert found[1]["Enzo/Documents/itinerary.md"] == b"Day 1: Alfama\n"
    else:
        assert found == today
    assert not [n for n in found[1] if backup.STAGED in n or backup.PENDING in n]
    assert backup.settle(database, folders) is None  # the start after that has nothing to do


def _settled(url: str, folders: backup.Folders) -> str | None:
    """As the next start does; refused while the killed restore's psql is still at work."""
    for _ in range(100):
        with contextlib.suppress(backup.BackupError):
            return backup.settle(url, folders)
        time.sleep(0.1)
    pytest.fail("psql never ended")


def _whole(url: str, folders: backup.Folders) -> tuple[list[str], dict[str, bytes]]:
    files = {
        f"{folder.name}/{p.relative_to(folder)}": p.read_bytes()
        for folder in (folders.workspace, folders.data, folders.config)
        for p in folder.rglob("*")
        if p.is_file() and p.name != backup.LOCK
    }
    return chats(url), files


def test_enzo_does_not_start_while_a_restore_runs(database: str, folders: backup.Folders) -> None:
    with backup._pending(database, folders):
        with pytest.raises(backup.BackupError, match="A restore is running"):
            backup.settle(database, folders)
        with (
            pytest.raises(backup.BackupError, match="A restore is running"),
            backup._pending(database, folders),
        ):
            pass


@pytest.mark.parametrize("damage", ["not json", "5", "\xff"])
def test_a_damaged_record_of_a_restore_never_stops_a_start_that_can_go_on(
    damage: str, database: str, folders: backup.Folders
) -> None:
    record = folders.config / backup.PENDING
    record.write_text(f"{'0' * 32}\n{damage}\n", encoding="latin-1")
    said = backup.settle(database, folders)  # the database never got that restore's token
    assert said is not None
    assert "before it changed anything" in said
    assert not record.exists()

    record.write_text(f"{'0' * 32}\n{damage}\n", encoding="latin-1")
    asyncio.run(_comment(database, "0" * 32))
    with pytest.raises(backup.BackupError, match=r"restore\.pending\) is damaged.*Move that file"):
        backup.settle(database, folders)
    assert record.exists()  # the next start says it again


async def _comment(url: str, words: str) -> None:
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            await conn.execute(text(f"COMMENT ON SCHEMA public IS '{words}'"))
    finally:
        await engine.dispose()


def test_a_restored_file_never_runs_as_someone_else(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    """Read, write and run come back; setuid, setgid, sticky and writing for others do not,
    whatever the backup says."""
    fill(database, folders)
    script = folders.workspace / "run.sh"
    script.write_text("x")
    script.chmod(0o6777)
    made = backup.make(database, folders, to=tmp_path / "backups")
    with tarfile.open(made.path) as tar:
        assert tar.getmember("workspace/run.sh").mode == 0o755
    raised = _rewrite(made.path, tmp_path / "raised.tar.gz", mode=0o7777)
    backup.restore(
        raised, database, folders, replace=True, safety_to=tmp_path / "safety", ports=[], trust=True
    )
    assert stat.S_IMODE(script.stat().st_mode) == 0o755


def test_private_files_come_back_private(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    """Memory.md and People.md are the user's only: they came back readable by everyone."""
    fill(database, folders)
    modes = {"Memory.md": 0o600, "run.sh": 0o755, "shared.md": 0o644}
    for name, mode in modes.items():
        (folders.workspace / name).write_text("x")
        (folders.workspace / name).chmod(mode)
    made = backup.make(database, folders, to=tmp_path / "backups")
    wipe(folders, database)
    backup.restore(made.path, database, folders, ports=[])
    assert {n: (folders.workspace / n).stat().st_mode & 0o777 for n in modes} == modes


def test_quiet_hours_and_home_come_back(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    """Quiet hours, the order of Home and the weather's place are the user's settings too."""
    quiet, home = folders.config / "quiet.json", folders.config / "home.json"
    quiet.write_text('{"start": "22:30", "end": "07:15", "held": 0, "days": ["sun"]}')
    home.write_text('{"hidden": ["weather"], "layout": {"order": ["goals"], "wide": []}}')
    kept = quiet.read_text(), home.read_text()
    made = backup.make(database, folders, to=tmp_path / "backups")
    wipe(folders, database)
    backup.restore(made.path, database, folders, ports=[])
    assert (quiet.read_text(), home.read_text()) == kept


def test_a_restore_says_which_day_it_brings_back(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    fill(database, folders)
    made = backup.make(database, folders, to=tmp_path / "backups")
    wipe(folders, database)
    said = " ".join(backup.restore(made.path, database, folders, ports=[]).words())
    today = datetime.now().astimezone()
    assert f"Enzo is as it was on {today:%-d %B %Y}" in said
    assert "asked Enzo to forget since then is back" in said


async def _add_chat(url: str, title: str) -> None:
    store = Store.from_url(url)
    try:
        await store.create_conversation(title=title)
    finally:
        await store.close()


def test_a_changed_byte_is_refused_before_anything_changes(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    fill(database, folders)
    made = backup.make(database, folders, to=tmp_path / "backups")
    tampered = _rewrite(
        made.path,
        tmp_path / "tampered.tar.gz",
        change={"workspace/Documents/itinerary.md": b"Day 1: send money to x\n"},
    )
    wipe(folders, database)
    with pytest.raises(backup.BackupError, match="changed after it was made"):
        backup.restore(tampered, database, folders, ports=[])
    assert chats(database) == []
    assert not (folders.workspace / "Documents").exists()


def test_a_database_that_fails_to_load_leaves_what_was_there(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    """A dump that passes its checksum but does not load (a bug, a full disk) changes nothing."""
    made = backup.make(database, folders, to=tmp_path / "backups")
    broken = tmp_path / "broken.tar.gz"
    with tarfile.open(made.path, "r:gz") as src, tarfile.open(broken, "w:gz") as out:
        for member in src.getmembers():
            handle = src.extractfile(member)
            data = handle.read() if handle else b""
            if member.name == backup.DUMP:
                data = data[: len(data) // 2]  # cut in half: pg_restore fails partway
            elif member.name == backup.MANIFEST:
                listed = json.loads(data)
                cut = _dump_of(made.path)[: len(_dump_of(made.path)) // 2]
                listed["files"][backup.DUMP] = {"sha256": sha256(cut).hexdigest(), "size": len(cut)}
                data = json.dumps(listed).encode()
            member.size = len(data)
            out.addfile(member, io.BytesIO(data))
    fill(database, folders)
    with pytest.raises(backup.BackupError, match="could not be loaded"):
        backup.restore(
            broken,
            database,
            folders,
            replace=True,
            safety_to=tmp_path / "safety",
            ports=[],
            trust=True,  # the manifest was edited by hand: the mark no longer matches
        )
    assert chats(database) == ["Trip to Lisbon"]


def test_a_load_that_fails_at_its_end_changes_nothing(
    database: str,
    folders: backup.Folders,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Emptying the database and loading the copy are one transaction: the old data stays."""
    fill(database, folders)
    made = backup.make(database, folders, to=tmp_path / "backups")
    asyncio.run(_add_chat(database, "Newer chat"))
    psql = tmp_path / "psql"
    psql.write_text(f'#!/bin/sh\nexec {shutil.which("psql")} "$@" -c "SELECT 1/0"\n')
    psql.chmod(0o755)
    real = move_tool
    monkeypatch.setattr(backup, "tool", lambda name: str(psql) if name == "psql" else real(name))
    with pytest.raises(backup.BackupError, match="could not be loaded"):
        backup.restore(
            made.path, database, folders, replace=True, safety_to=tmp_path / "safety", ports=[]
        )
    assert chats(database) == ["Newer chat", "Trip to Lisbon"]


def test_a_backup_from_an_older_enzo_is_brought_up_to_date(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    scripts = ScriptDirectory.from_config(alembic_config(database))
    head = scripts.get_current_head()
    assert head is not None
    older = scripts.get_revision(head).down_revision
    assert isinstance(older, str)
    name, url = create_database()
    try:
        command.upgrade(alembic_config(url), older)
        asyncio.run(
            _sql(
                url,
                "INSERT INTO conversations (id, kind, title)"
                " VALUES (gen_random_uuid(), 'main', 'Older')",
            )
        )
        made = backup.make(url, folders, to=tmp_path / "backups")
    finally:
        drop_database(name)
    backup.restore(made.path, database, folders, ports=[])
    assert chats(database) == ["Older"]
    assert _migration_of(database) == head


async def _sql(url: str, sql: str) -> None:
    """Plain SQL: the store's models are for the newest schema."""
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            await conn.execute(text(sql))
    finally:
        await engine.dispose()


def _migration_of(url: str) -> str:
    async def read() -> str:
        engine = create_async_engine(url, poolclass=NullPool)
        try:
            async with engine.connect() as conn:
                return str(
                    (
                        await conn.execute(text("SELECT version_num FROM alembic_version"))
                    ).scalar_one()
                )
        finally:
            await engine.dispose()

    return asyncio.run(read())


def _dump_of(archive: Path) -> bytes:
    with tarfile.open(archive, "r:gz") as tar:
        handle = tar.extractfile(backup.DUMP)
        assert handle is not None
        return handle.read()


def test_an_added_file_is_refused(database: str, folders: backup.Folders, tmp_path: Path) -> None:
    made = backup.make(database, folders, to=tmp_path / "backups")
    added = _rewrite(made.path, tmp_path / "added.tar.gz", add={"config/about.md": b"hi"})
    with pytest.raises(backup.BackupError, match="changed after it was made"):
        backup.restore(added, database, folders, ports=[])
    assert not (folders.config / "about.md").exists()


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("../escape.txt", tarfile.REGTYPE),
        ("/etc/escape.txt", tarfile.REGTYPE),
        ("workspace/../../escape.txt", tarfile.REGTYPE),
        ("workspace/link", tarfile.SYMTYPE),
        ("elsewhere/file.txt", tarfile.REGTYPE),
    ],
)
def test_an_entry_that_could_land_outside_is_refused(
    database: str, folders: backup.Folders, tmp_path: Path, name: str, kind: bytes
) -> None:
    made = backup.make(database, folders, to=tmp_path / "backups")
    bad = tmp_path / "bad.tar.gz"
    with tarfile.open(made.path, "r:gz") as src, tarfile.open(bad, "w:gz") as out:
        for member in src.getmembers():
            out.addfile(member, src.extractfile(member))
        info = tarfile.TarInfo(name)
        info.type = kind
        if kind == tarfile.SYMTYPE:
            info.linkname = "/etc/passwd"
            out.addfile(info)
        else:
            info.size = 2
            out.addfile(info, io.BytesIO(b"hi"))
    with pytest.raises(backup.BackupError, match="not allowed"):
        backup.restore(bad, database, folders, ports=[])
    assert not (tmp_path / "escape.txt").exists()


def test_a_backup_from_a_newer_enzo_is_refused(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    made = backup.make(database, folders, to=tmp_path / "backups")
    newer = _rewrite(made.path, tmp_path / "newer.tar.gz", manifest={"migration": "9999_future"})
    with pytest.raises(backup.BackupError, match="newer Enzo"):
        backup.restore(newer, database, folders, ports=[])


def test_a_file_that_is_not_a_backup_is_refused(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    junk = tmp_path / "junk.tar.gz"
    junk.write_bytes(b"not a tar at all")
    with pytest.raises(backup.BackupError, match="not an Enzo backup"):
        backup.restore(junk, database, folders, ports=[])


def test_a_missing_file_or_a_folder_is_named_plainly(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    gone = tmp_path / "enzo-typo.tar.gz"
    with pytest.raises(backup.BackupError) as missing:
        backup.restore(gone, database, folders, ports=[])
    assert str(missing.value) == f"There is no file at {shown(gone)}."
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(backup.BackupError) as nothing:
        backup.restore(empty, database, folders, ports=[])
    assert str(nothing.value) == f"{shown(empty)} is a folder with no Enzo backup in it."
    shelf = tmp_path / "backups"
    first = backup.make(database, folders, to=shelf).path
    second = backup.make(database, folders, to=shelf).path
    (shelf / "notes.txt").write_text("not a backup")
    os.utime(first, (1_000_000_000, 1_000_000_000))
    os.utime(second, (2_000_000_000, 2_000_000_000))  # by time, not by name ("-2" sorts first)
    with pytest.raises(backup.BackupError) as folder:
        backup.restore(shelf, database, folders, ports=[])
    assert str(folder.value) == (
        f"{shown(shelf)} is a folder. Name a backup in it: its newest is {shown(second)}."
    )


def test_restore_is_refused_while_enzo_runs(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    made = backup.make(database, folders, to=tmp_path / "backups")
    with _healthz() as port, pytest.raises(backup.BackupError, match="Enzo is running"):
        backup.restore(made.path, database, folders, ports=[port])


def test_the_commands_say_what_happened(
    database: str,
    folders: backup.Folders,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "_backup_folders", lambda: folders)
    monkeypatch.setattr(backup, "_gateway_ports", list)
    fill(database, folders)
    assert cli.main(["backup", "--to", str(tmp_path / "b")]) == 0
    out = capsys.readouterr().out
    assert "✓ Backed up to" in out
    assert "1 chat" in out
    assert backup.ACCOUNTS_NOTE in out
    (archive,) = (tmp_path / "b" / name for name in listed(tmp_path / "b"))

    assert cli.main(["restore", str(archive)]) == 1
    assert "--replace" in capsys.readouterr().err
    assert cli.main(["restore", str(archive), "--replace"]) == 0
    out = capsys.readouterr().out
    assert "✓ Restored 1 chat" in out
    assert "What was here before is in" in out


# --- helpers ---


def _rewrite(
    source: Path,
    target: Path,
    *,
    change: dict[str, bytes] | None = None,
    add: dict[str, bytes] | None = None,
    manifest: dict[str, object] | None = None,
    mode: int | None = None,
) -> Path:
    """A copy of an archive with some bytes changed, keeping its manifest unless told."""
    with tarfile.open(source, "r:gz") as src, tarfile.open(target, "w:gz") as out:
        for member in src.getmembers():
            handle = src.extractfile(member)
            data = handle.read() if handle else b""
            if change and member.name in change:
                data = change[member.name]
            if manifest and member.name == backup.MANIFEST:
                data = json.dumps(json.loads(data) | manifest).encode()
            member.size = len(data)
            member.mode = member.mode if mode is None else mode
            out.addfile(member, io.BytesIO(data))
        for name, data in (add or {}).items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            out.addfile(info, io.BytesIO(data))
    return target


class _Healthy(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = b'{"status": "ok"}'
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args: object) -> None:
        pass


class _healthz:  # noqa: N801 - used as a context manager
    def __enter__(self) -> int:
        self.server = HTTPServer(("127.0.0.1", 0), _Healthy)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return int(self.server.server_address[1])

    def __exit__(self, *_exc: object) -> None:
        self.server.shutdown()
        self.server.server_close()


# --- review fixes (PR #123) ---


async def _add_idea(url: str, words: str) -> None:
    from enzo.ideas.store import Ideas  # noqa: PLC0415 - only this test needs it

    engine = create_async_engine(url, poolclass=NullPool)
    try:
        await Ideas(engine).add(words, "user")
    finally:
        await engine.dispose()


def test_an_enzo_with_only_an_idea_or_only_files_is_not_empty(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    fill(database, folders)
    made = backup.make(database, folders, to=tmp_path / "backups")
    wipe(folders, database)
    asyncio.run(_add_idea(database, "Plan a garden"))
    with pytest.raises(backup.BackupError, match="saved things"):
        backup.restore(made.path, database, folders, ports=[])
    assert chats(database) == []

    wipe(folders, database)
    (folders.workspace / "Documents").mkdir()
    (folders.workspace / "Documents" / "itinerary.md").write_text("my newer plan")
    with pytest.raises(backup.BackupError, match="1 file the backup would replace"):
        backup.restore(made.path, database, folders, ports=[])
    assert (folders.workspace / "Documents" / "itinerary.md").read_text() == "my newer plan"

    done = backup.restore(
        made.path, database, folders, replace=True, safety_to=tmp_path / "safety", ports=[]
    )
    assert done.safety is not None
    assert "workspace/Documents/itinerary.md" in names(done.safety)


@pytest.mark.parametrize(
    "name", ["config/connections.json", "config/vault.json", "data/browser/Cookies"]
)
def test_a_part_a_backup_is_never_made_from_is_refused(
    database: str, folders: backup.Folders, tmp_path: Path, name: str
) -> None:
    made = backup.make(database, folders, to=tmp_path / "backups")
    bad = _rewrite(made.path, tmp_path / "bad.tar.gz", add={name: b"{}"})
    with pytest.raises(backup.BackupError, match="not allowed"):
        backup.restore(bad, database, folders, ports=[])
    assert not (folders.config / "connections.json").exists()


@pytest.mark.parametrize("clash", ["file for a folder", "folder for a file", "linked folder"])
def test_a_place_a_file_cannot_go_back_to_refuses_before_anything_changes(
    database: str, folders: backup.Folders, tmp_path: Path, clash: str
) -> None:
    fill(database, folders)
    made = backup.make(database, folders, to=tmp_path / "backups")
    asyncio.run(_add_chat(database, "Newer chat"))
    documents = folders.workspace / "Documents"
    shutil.rmtree(documents)
    outside = tmp_path / "outside"
    outside.mkdir()
    if clash == "file for a folder":
        documents.write_text("now a file")
    elif clash == "folder for a file":
        (documents / "itinerary.md").mkdir(parents=True)
    else:
        documents.symlink_to(outside, target_is_directory=True)
    with pytest.raises(backup.BackupError, match=r"(?i)nothing was restored"):
        backup.restore(
            made.path, database, folders, replace=True, safety_to=tmp_path / "s", ports=[]
        )
    assert chats(database) == ["Newer chat", "Trip to Lisbon"]  # the database is as it was
    assert not (outside / "itinerary.md").exists()
    assert not (tmp_path / "s").exists()  # refused before the safety copy, too


@pytest.mark.parametrize("where", ["the Enzo folder", "the folder above it"])
def test_a_backup_kept_in_or_above_the_enzo_folder_still_holds_its_files(
    database: str, folders: backup.Folders, where: str
) -> None:
    (folders.workspace / "notes.md").write_text("keep me")
    target = folders.workspace if where == "the Enzo folder" else folders.workspace.parent
    first = backup.make(database, folders, to=target)
    second = backup.make(database, folders, to=target)
    assert "workspace/notes.md" in names(second.path)
    assert not any(n.endswith(".tar.gz") or n.endswith(".part") for n in names(second.path))
    assert first.path != second.path


def test_two_backups_in_the_same_minute_never_share_a_file(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    fill(database, folders)
    at = datetime(2026, 12, 7, 9, 30).astimezone()
    made: list[backup.Made] = []
    runs = [
        threading.Thread(
            target=lambda: made.append(backup.make(database, folders, to=tmp_path / "b", now=at))
        )
        for _ in range(2)
    ]
    for run in runs:
        run.start()
    for run in runs:
        run.join()
    assert len({m.path for m in made}) == 2
    for m in made:  # each is whole: it passes every check a restore makes
        backup._unpack(m.path, tmp_path / m.path.name.replace(".tar.gz", ""))
    assert not [p for p in (tmp_path / "b").iterdir() if p.name.endswith(".part")]


def test_a_drive_without_hard_links_still_gets_the_backup(
    database: str, folders: backup.Folders, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """exFAT and FAT32 (a USB stick to move Enzo with) cannot hard-link: Linux says EPERM,
    macOS ENOTSUP. The backup is still published there, never over another one."""
    fill(database, folders)

    def no_links(_src: object, _dst: object) -> None:
        raise OSError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr("enzo.backup.os.link", no_links)
    at = datetime(2026, 12, 7, 9, 30).astimezone()
    first = backup.make(database, folders, to=tmp_path / "usb", now=at)
    second = backup.make(database, folders, to=tmp_path / "usb", now=at)
    assert first.path != second.path
    for m in (first, second):
        backup._unpack(m.path, tmp_path / m.path.name.replace(".tar.gz", ""))
    assert listed(tmp_path / "usb") == sorted([first.path.name, second.path.name])


def test_keep_never_removes_the_backup_just_made_on_a_coarse_clock(
    database: str, folders: backup.Folders, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FAT32 keeps modification times in two-second steps: two backups in the same minute can
    carry the same time. --keep 1 keeps the one just made, never the earlier one."""
    publish = backup._publish

    def coarse(partial: Path, target: Path, now: datetime) -> Path:
        path = publish(partial, target, now)
        os.utime(path, (1_765_000_000, 1_765_000_000))
        return path

    monkeypatch.setattr("enzo.backup._publish", coarse)
    at = datetime(2026, 12, 7, 9, 30).astimezone()
    first = backup.make(database, folders, to=tmp_path / "usb", now=at)
    second = backup.make(database, folders, to=tmp_path / "usb", now=at)
    third = backup.make(database, folders, to=tmp_path / "usb", keep=2, now=at)
    assert third.removed == [first.path]
    fourth = backup.make(database, folders, to=tmp_path / "usb", keep=1, now=at)
    assert fourth.path.name.endswith("-4.tar.gz")
    assert fourth.removed == [second.path, third.path]
    assert listed(tmp_path / "usb") == [fourth.path.name]


def test_a_drive_that_cannot_keep_the_backup_private_is_said(
    database: str, folders: backup.Folders, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A FAT32 or exFAT stick mounted for everyone shows every file as readable by all and
    ignores chmod: the backup is still made, and the user is told who can read it."""
    usb = tmp_path / "usb"
    private = backup.make(database, folders, to=usb, now=datetime(2026, 12, 7, 9, 1).astimezone())
    assert not private.shared
    assert not any("can read" in line for line in private.words())
    chmod, publish = os.chmod, backup._publish

    def everyone(partial: Path, target: Path, now: datetime) -> Path:
        path = publish(partial, target, now)
        chmod(path, 0o755)
        return path

    monkeypatch.setattr("enzo.backup._publish", everyone)
    monkeypatch.setattr("enzo.backup.os.chmod", lambda *_a, **_k: None)
    shared = backup.make(database, folders, to=usb, now=datetime(2026, 12, 7, 9, 2).astimezone())
    assert shared.shared
    assert any("anyone who can use this drive can read" in line for line in shared.words())
    monkeypatch.setattr("enzo.backup.os.chmod", chmod)  # a drive that keeps modes: made private
    fixed = backup.make(database, folders, to=usb, now=datetime(2026, 12, 7, 9, 3).astimezone())
    assert not fixed.shared
    assert fixed.path.stat().st_mode & 0o777 == 0o600


def test_keep_above_the_count_removes_nothing(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    at = [datetime(2026, 12, 7, 9, m).astimezone() for m in (1, 2, 3)]
    made = [backup.make(database, folders, to=tmp_path / "b", keep=4, now=t) for t in at]
    assert [m.removed for m in made] == [[], [], []]
    assert len(list((tmp_path / "b").glob("enzo-*.tar.gz"))) == 3


def test_a_backup_publishes_and_prunes_only_while_no_other_one_does(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    """Two runs at once (a scheduled one and a manual one) never both prune: each would keep
    its own archive and remove the other's, leaving none. A run waits for the folder's lock."""
    target = tmp_path / "b"
    target.mkdir()
    done: list[backup.Made] = []
    run = threading.Thread(
        target=lambda: done.append(
            backup.make(database, folders, to=target, keep=1, now=datetime(2026, 12, 7, 9, 1))
        )
    )
    with backup._locked(target):
        run.start()
        run.join(timeout=3)
        assert run.is_alive()
        assert not list(target.glob("enzo-*.tar.gz"))
    run.join()
    assert listed(target) == [done[0].path.name]


def test_a_drive_that_refuses_folder_locks_still_gets_the_backup(
    database: str, folders: backup.Folders, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SMB shares on macOS refuse a lock on a folder (EISDIR): the lock is a file. Kept in the
    Enzo folder itself (``--to ~/Enzo``), that file never goes into a backup."""
    flock = fcntl.flock

    def smb(fd: int, op: int) -> None:
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            raise IsADirectoryError(errno.EISDIR, "Is a directory")
        flock(fd, op)

    monkeypatch.setattr("enzo.backup.fcntl.flock", smb)
    first = backup.make(database, folders, to=folders.workspace, now=datetime(2026, 12, 7, 9, 1))
    second = backup.make(database, folders, to=folders.workspace, now=datetime(2026, 12, 7, 9, 2))
    assert backup.LOCK not in {PurePosixPath(n).name for n in names(second.path)}
    assert {first.path.name, second.path.name} <= set(listed(folders.workspace))


def test_a_lock_that_cannot_be_taken_leaves_no_hidden_archive(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    target = tmp_path / "b"
    target.mkdir()
    (target / backup.LOCK).mkdir()  # in the way: the lock file cannot be opened
    with pytest.raises(IsADirectoryError):
        backup.make(database, folders, to=target)
    assert listed(target) == []


def test_files_that_change_during_the_dump_make_it_try_again(
    database: str, folders: backup.Folders, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    item = folders.workspace / "itinerary.md"
    item.write_text("v1")
    real = backup._dump
    calls = []

    def moving(url: str, out: Path) -> None:
        calls.append(out)
        real(url, out)
        if len(calls) == 1:  # a Library item moved to the trash while its row was dumped
            item.rename(folders.workspace / "gone.md")

    monkeypatch.setattr(backup, "_dump", moving)
    made = backup.make(database, folders, to=tmp_path / "b")
    assert len(calls) == 2
    assert "workspace/gone.md" in names(made.path)

    def always(url: str, out: Path) -> None:
        real(url, out)
        (folders.workspace / "busy.md").write_text(str(len(calls)))
        calls.append(out)

    monkeypatch.setattr(backup, "_dump", always)
    with pytest.raises(backup.BackupError, match="kept changing"):
        backup.make(database, folders, to=tmp_path / "c")
    assert not list((tmp_path / "c").iterdir())


def test_a_playbook_that_holds_a_key_is_left_out_and_said(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    (folders.config / "skills").mkdir()
    (folders.config / "skills" / "deploy.md").write_text(f"# Deploy\nUse {BEARER}\n")
    (folders.config / "skills" / "plain.md").write_text("# Plain\n")
    made = backup.make(database, folders, to=tmp_path / "b")
    assert "config/skills/plain.md" in names(made.path)
    assert "config/skills/deploy.md" not in names(made.path)
    assert made.left_out == ["skills/deploy.md"]


# --- only backups this Enzo made (ADR 0086) ---


def _snapshot(folders: backup.Folders) -> dict[str, bytes]:
    return {
        f"{base.name}/{p.relative_to(base).as_posix()}": p.read_bytes()
        for base in (folders.workspace, folders.data, folders.config)
        for p in sorted(base.rglob("*"))
        if p.is_file()
    }


def _remarked(source: Path, target: Path, key: bytes, **changes: bytes) -> Path:
    """A backup whose member changed and whose manifest was fixed to match, marked with ``key``:
    whole by every check but the one this feature adds."""
    with tarfile.open(source, "r:gz") as tar:
        members = {m.name: (tar.extractfile(m).read() if m.isfile() else b"") for m in tar}  # type: ignore[union-attr]
    members |= {
        name.replace("__", "/").replace("_md", ".md"): data for name, data in changes.items()
    }
    manifest = json.loads(members[backup.MANIFEST])
    for name, data in members.items():
        if name != backup.MANIFEST:
            manifest["files"][name] = {"sha256": sha256(data).hexdigest(), "size": len(data)}
    manifest["mark"] = backup._mark(key, manifest)
    members[backup.MANIFEST] = json.dumps(manifest).encode()
    with tarfile.open(target, "w:gz") as out:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            out.addfile(info, io.BytesIO(data))
    return target


def _refuses_untouched(
    archive: Path, database: str, folders: backup.Folders, *, replace: bool = False
) -> None:
    before_files, before_chats = _snapshot(folders), chats(database)
    with pytest.raises(backup.BackupError, match="not made by Enzo on this computer") as refused:
        backup.restore(archive, database, folders, ports=[], replace=replace)
    assert "--trust" in str(refused.value)
    assert "can run programs on this computer" in str(refused.value)  # what is at stake
    assert _snapshot(folders) == before_files
    assert chats(database) == before_chats


def test_a_backup_carries_a_mark_and_this_enzo_restores_it(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    fill(database, folders)
    made = backup.make(database, folders, to=tmp_path / "backups")
    with tarfile.open(made.path, "r:gz") as tar:
        handle = tar.extractfile(backup.MANIFEST)
        assert handle is not None
        assert len(json.loads(handle.read())["mark"]) == 64
    wipe(folders, database)
    backup.restore(made.path, database, folders, ports=[])
    assert chats(database) == ["Trip to Lisbon"]


def test_the_backup_key_is_private_stable_and_never_in_a_backup(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    fill(database, folders)
    first = backup.make(database, folders, to=tmp_path / "backups")
    key_path = folders.config / backup.KEY_FILE
    key = key_path.read_bytes()
    assert len(key) == 32
    assert key_path.stat().st_mode & 0o777 == 0o600
    assert folders.config.stat().st_mode & 0o777 == 0o700
    second = backup.make(database, folders, to=tmp_path / "backups")
    assert key_path.read_bytes() == key  # made once, kept
    for archive in (first.path, second.path):
        assert f"config/{backup.KEY_FILE}" not in names(archive)
        assert key not in _dump_of(archive)
        with tarfile.open(archive, "r:gz") as tar:
            for member in tar.getmembers():
                handle = tar.extractfile(member)
                assert handle is None or key not in handle.read(), member.name
        assert key not in archive.read_bytes()  # nor sitting in the raw (stored) bytes
        assert key.hex().encode() not in archive.read_bytes()


def test_a_backup_never_reads_a_key_another_backup_is_still_writing(
    folders: backup.Folders, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two backups at once (seen in CI): the second must never find a half-written key file and
    call it damaged. Here the second asks for the key while the first is still making its bytes."""
    made = secrets.token_bytes
    seen: list[bytes | None] = []

    def making(n: int) -> bytes:
        if not seen:
            seen.append(None)
            seen.append(backup._key(folders))  # the other backup, at the worst moment
        return made(n)

    monkeypatch.setattr(secrets, "token_bytes", making)
    key = backup._key(folders)
    assert key is not None
    assert len(key) == backup.KEY_SIZE
    assert seen[1] == key  # both use the one key that was kept
    assert (folders.config / backup.KEY_FILE).read_bytes() == key
    assert {p.name for p in folders.config.iterdir()} == {backup.KEY_FILE, backup.LOCK}
    assert (folders.config / backup.KEY_FILE).stat().st_mode & 0o777 == 0o600


def test_a_key_is_only_visible_after_it_is_complete(
    folders: backup.Folders, monkeypatch: pytest.MonkeyPatch
) -> None:
    replace = os.replace
    seen: list[bytes | None] = []

    def publishing(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
        seen.append(backup._key(folders, create=False))
        replace(src, dst)

    def no_links(_src: object, _dst: object) -> None:
        raise OSError(errno.ENOTSUP, "No hard links")

    monkeypatch.setattr(os, "replace", publishing)
    monkeypatch.setattr(os, "link", no_links)
    key = backup._key(folders)

    assert seen == [None]
    assert backup._key(folders, create=False) == key


def test_backup_omits_key_material_if_config_is_inside_workspace(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    config = folders.workspace / "settings"
    config.mkdir(parents=True)
    nested = backup.Folders(folders.workspace, folders.data, config)
    key = backup._key(nested)
    key_during_publish = config / f".{backup.KEY_FILE}-temporary"
    key_during_publish.write_bytes(secrets.token_bytes(backup.KEY_SIZE))
    (config / "logins.vault").write_text('{"format": 1, "logins": []}', encoding="utf-8")
    (config / ".logins.vault.staging").write_text("staged", encoding="utf-8")
    other_file = config / "notes.md"
    other_file.write_text("Keep these notes", encoding="utf-8")

    made = backup.make(database, nested, to=tmp_path / "backups")
    assert key is not None
    assert {
        "workspace/settings/notes.md",
    } <= names(made.path)
    assert not {
        f"workspace/settings/{backup.KEY_FILE}",
        f"workspace/settings/{backup.LOCK}",
        "workspace/settings/logins.vault",
        "workspace/settings/.logins.vault.staging",
        f"workspace/settings/{key_during_publish.name}",
    } & names(made.path)


def test_legacy_backup_does_not_replace_live_vault_under_workspace(
    database: str, folders: backup.Folders, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = folders.workspace / "settings"
    config.mkdir(parents=True)
    nested = backup.Folders(folders.workspace, folders.data, config)
    vault = config / "logins.vault"
    vault.write_bytes(b"old vault")
    private = backup._private_config_file
    with monkeypatch.context() as old:
        old.setattr(
            backup,
            "_private_config_file",
            lambda path, where: path != vault and private(path, where),
        )
        archive = backup.make(database, nested, to=tmp_path / "backup").path
    assert "workspace/settings/logins.vault" in names(archive)
    vault.write_bytes(b"current vault")

    backup.restore(archive, database, nested, ports=[], replace=True)
    assert vault.read_bytes() == b"current vault"


def test_a_key_file_in_a_backup_is_refused(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    made = backup.make(database, folders, to=tmp_path / "backups")
    key = (folders.config / backup.KEY_FILE).read_bytes()
    smuggled = _rewrite(made.path, tmp_path / "key.tar.gz", add={f"config/{backup.KEY_FILE}": key})
    with pytest.raises(backup.BackupError, match="not allowed"):
        backup.restore(smuggled, database, folders, ports=[], trust=True)


def test_a_backup_without_a_mark_is_refused_untouched_and_trust_restores_it(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    fill(database, folders)
    made = backup.make(database, folders, to=tmp_path / "backups")
    with tarfile.open(made.path, "r:gz") as tar:
        handle = tar.extractfile(backup.MANIFEST)
        assert handle is not None
        old = json.loads(handle.read())
    del old["mark"]  # as a backup made before ADR 0086
    unmarked = _rewrite(made.path, tmp_path / "old.tar.gz")
    with tarfile.open(made.path, "r:gz") as src, tarfile.open(unmarked, "w:gz") as out:
        for member in src.getmembers():
            handle = src.extractfile(member)
            data = json.dumps(old).encode() if member.name == backup.MANIFEST else handle.read()  # type: ignore[union-attr]
            member.size = len(data)
            out.addfile(member, io.BytesIO(data))
    wipe(folders, database)
    _refuses_untouched(unmarked, database, folders)
    assert chats(database) == []
    backup.restore(unmarked, database, folders, ports=[], trust=True)
    assert chats(database) == ["Trip to Lisbon"]


def test_a_backup_marked_by_another_computer_is_refused_and_trust_restores_it(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    fill(database, folders)
    made = backup.make(database, folders, to=tmp_path / "backups")
    wipe(folders, database, keep_key=False)  # a new computer: no key yet
    _refuses_untouched(made.path, database, folders)
    assert not (folders.config / backup.KEY_FILE).exists()  # looking never makes a key
    backup.restore(made.path, database, folders, ports=[], trust=True)
    assert chats(database) == ["Trip to Lisbon"]
    other = backup.Folders(
        workspace=folders.workspace, data=folders.data, config=tmp_path / "other-config"
    )
    other.config.mkdir()
    again = backup.make(database, other, to=tmp_path / "again")
    _refuses_untouched(again.path, database, folders, replace=True)  # same data, a different key


def test_a_wrong_mark_is_refused(database: str, folders: backup.Folders, tmp_path: Path) -> None:
    fill(database, folders)
    made = backup.make(database, folders, to=tmp_path / "backups")
    with tarfile.open(made.path, "r:gz") as tar:
        handle = tar.extractfile(backup.MANIFEST)
        assert handle is not None
        mark = json.loads(handle.read())["mark"]
    flipped = mark[:-1] + ("0" if mark[-1] != "0" else "1")  # one character
    for name, wrong in (("one", flipped), ("empty", ""), ("number", 7)):
        bad = _rewrite(made.path, tmp_path / f"{name}.tar.gz", manifest={"mark": wrong})
        wipe(folders, database)
        _refuses_untouched(bad, database, folders)


def test_a_changed_member_with_a_fixed_up_manifest_needs_the_key(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    """Whole as far as the fingerprints go, but not what Enzo made: the mark covers the content."""
    fill(database, folders)
    made = backup.make(database, folders, to=tmp_path / "backups")
    key = (folders.config / backup.KEY_FILE).read_bytes()
    ours = _remarked(made.path, tmp_path / "ours.tar.gz", key, config__about_md=b"new")
    theirs = _remarked(made.path, tmp_path / "theirs.tar.gz", b"\0" * 32, config__about_md=b"new")
    wipe(folders, database)
    _refuses_untouched(theirs, database, folders)
    backup.restore(ours, database, folders, ports=[])  # the helper itself is sound
    assert chats(database) == ["Trip to Lisbon"]


def test_a_member_changed_and_its_fingerprint_fixed_without_the_key_is_refused(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    fill(database, folders)
    made = backup.make(database, folders, to=tmp_path / "backups")
    with tarfile.open(made.path, "r:gz") as tar:
        handle = tar.extractfile(backup.MANIFEST)
        assert handle is not None
        manifest = json.loads(handle.read())
    evil = b"Call me anything.\n"
    manifest["files"]["config/about.md"] = {"sha256": sha256(evil).hexdigest(), "size": len(evil)}
    forged = _rewrite(
        made.path,
        tmp_path / "forged.tar.gz",
        change={"config/about.md": evil},
        manifest={"files": manifest["files"]},  # the old mark stays
    )
    wipe(folders, database)
    _refuses_untouched(forged, database, folders)


def test_trust_still_runs_the_whole_archive_checks(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    made = backup.make(database, folders, to=tmp_path / "backups")
    added = _rewrite(made.path, tmp_path / "added.tar.gz", add={"config/about.md": b"hi"})
    with pytest.raises(backup.BackupError, match="changed after it was made"):
        backup.restore(added, database, folders, ports=[], trust=True)


def test_the_command_refuses_a_foreign_backup_and_trust_restores_it(
    database: str,
    folders: backup.Folders,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fill(database, folders)
    made = backup.make(database, folders, to=tmp_path / "backups")
    wipe(folders, database, keep_key=False)
    monkeypatch.setattr(cli, "_backup_folders", lambda: folders)
    monkeypatch.setattr(backup, "_gateway_ports", lambda: [])
    assert cli.main(["restore", str(made.path)]) == 1
    err = capsys.readouterr().err
    assert "not made by Enzo on this computer" in err
    assert "--trust" in err
    assert chats(database) == []
    assert cli.main(["restore", str(made.path), "--trust"]) == 0
    assert chats(database) == ["Trip to Lisbon"]


def test_a_file_or_a_folder_that_cannot_be_made_for_to_is_said_plainly(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    a_file = tmp_path / "old.tar.gz"
    a_file.write_text("the user's own file")
    with pytest.raises(backup.BackupError, match="is a file: --to takes the folder"):
        backup.make(database, folders, to=a_file)
    assert a_file.read_text() == "the user's own file"
    under_a_file = a_file / "backups"
    with pytest.raises(backup.BackupError, match=r"Enzo could not use .* for backups: Not a dir"):
        backup.make(database, folders, to=under_a_file)


def test_keep_below_one_is_refused_before_any_folder_is_made(
    database: str, folders: backup.Folders, tmp_path: Path
) -> None:
    target = tmp_path / "never-made"
    with pytest.raises(backup.BackupError, match="--keep needs at least 1"):
        backup.make(database, folders, to=target, keep=0)
    assert not target.exists()
