"""A new version backs the database up by itself before it changes it, and an older version
opening a newer database says so in words (ADR 0068). Real database, dumps and archives."""

from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

import asyncpg
import pytest
from alembic import command
from alembic.script import ScriptDirectory

from enzo import backup
from enzo.store import migrate
from enzo.store.reach import NewerDatabaseError
from tests.pg import alembic_config, create_database, drop_database


class Db(NamedTuple):
    url: str
    plain: str  # the same database for asyncpg


def _plain(url: str) -> str:
    return url.replace("postgresql+asyncpg://", "postgresql://")


def _behind_head() -> str:
    scripts = ScriptDirectory.from_config(alembic_config("postgresql+asyncpg://x/y"))
    current = scripts.get_current_head()
    assert current is not None
    head = scripts.get_revision(current)
    assert head is not None
    assert isinstance(head.down_revision, str)
    return head.down_revision


@pytest.fixture
def old_database(monkeypatch: pytest.MonkeyPatch) -> Iterator[Db]:
    """A database an older Enzo made: one migration short of the newest, with a chat in it."""
    name, url = create_database()
    try:
        command.upgrade(alembic_config(url), _behind_head())
        monkeypatch.setenv("ENZO_DATABASE_URL", url)  # the system's pg_dump, not the bundled one
        run(
            _plain(url), "INSERT INTO conversations (kind, title) VALUES ('main', 'Trip to Lisbon')"
        )
        yield Db(url, _plain(url))
    finally:
        drop_database(name)


@pytest.fixture
def folders(tmp_path: Path) -> backup.Folders:
    found = backup.Folders(
        workspace=tmp_path / "Enzo", data=tmp_path / "data", config=tmp_path / "config"
    )
    for folder in (found.workspace, found.data, found.config):
        folder.mkdir()
    (found.workspace / "notes.md").write_text("packing list")
    return found


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """~/Enzo-backups, in the test's own folder."""
    usual = tmp_path / "Enzo-backups"
    monkeypatch.setattr(backup, "default_folder", lambda: usual)
    return usual


def run(plain: str, sql: str) -> object:
    import asyncio  # noqa: PLC0415

    async def go() -> object:
        conn = await asyncpg.connect(plain)
        try:
            return await conn.fetchval(sql)
        finally:
            await conn.close()

    return asyncio.run(go())


def version(db: Db) -> object:
    return run(db.plain, "SELECT version_num FROM alembic_version")


def test_an_update_backs_the_database_up_first_and_keeps_the_last_two(
    old_database: Db, folders: backup.Folders, home: Path
) -> None:
    mine = home / "enzo-2026-01-01-0900.tar.gz"  # the user's own backup, beside them
    home.mkdir()
    mine.write_bytes(b"theirs")
    made = [backup.before_update(old_database.url, folders) for _ in range(3)]
    assert all(m is not None for m in made)
    kept = sorted(p.name for p in backup.before_updates_folder().iterdir() if p.suffix == ".gz")
    assert len(kept) == 2
    assert made[2] is not None
    assert made[2].path.name in kept
    assert made[2].counts.chats == 1
    assert mine.read_bytes() == b"theirs"  # never pruned: it is not one of these
    assert backup.newest_before_update() == made[2].path
    assert version(old_database) == _behind_head()  # backing up changes nothing


def test_the_backup_folder_enzo_makes_is_private(
    old_database: Db, folders: backup.Folders, home: Path
) -> None:
    assert not home.exists()
    assert backup.before_update(old_database.url, folders) is not None
    assert home.stat().st_mode & 0o777 == 0o700
    assert backup.before_updates_folder().stat().st_mode & 0o777 == 0o700


def test_nothing_is_backed_up_when_no_migration_will_run(
    old_database: Db, folders: backup.Folders, home: Path
) -> None:
    command.upgrade(alembic_config(old_database.url), "head")
    assert backup.before_update(old_database.url, folders) is None
    assert not backup.before_updates_folder().exists()


def test_a_new_database_has_nothing_to_back_up(folders: backup.Folders, home: Path) -> None:
    name, url = create_database()
    try:
        assert backup.before_update(url, folders) is None
    finally:
        drop_database(name)


def test_too_little_room_changes_nothing_and_says_so(
    old_database: Db, folders: backup.Folders, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Usage(NamedTuple):
        total: int
        used: int
        free: int

    monkeypatch.setattr("enzo.backup.shutil.disk_usage", lambda _p: Usage(10**9, 10**9, 1024))
    with pytest.raises(backup.BackupError) as said:
        backup.before_update(old_database.url, folders)
    assert "1.0 KB free" in str(said.value)
    assert "Nothing was changed" in str(said.value)
    assert not any(backup.before_updates_folder().glob("*.gz"))
    assert version(old_database) == _behind_head()


def test_a_failed_backup_changes_nothing_and_says_why(
    old_database: Db, folders: backup.Folders, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(_url: str, _out: Path) -> None:
        msg = "Could not read Enzo's database: disk I/O error"
        raise backup.BackupError(msg)

    monkeypatch.setattr(backup, "_dump", broken)
    with pytest.raises(backup.BackupError) as said:
        backup.before_update(old_database.url, folders)
    assert "the backup failed: Could not read Enzo's database: disk I/O error" in str(said.value)
    assert "Nothing was changed" in str(said.value)
    assert not any(backup.before_updates_folder().glob("*"))
    assert version(old_database) == _behind_head()


def test_an_older_enzo_says_a_newer_one_changed_the_database_and_where_the_copy_is(
    old_database: Db, folders: backup.Folders, home: Path
) -> None:
    copy = backup.before_update(old_database.url, folders)
    assert copy is not None
    run(old_database.plain, "UPDATE alembic_version SET version_num = '9999'")  # a newer Enzo's
    with pytest.raises(NewerDatabaseError) as said:
        migrate.upgrade(old_database.url)
    words = str(said.value)
    assert "A newer Enzo changed this database" in words
    assert "Nothing was changed" in words
    assert "curl -fsSL" in words
    assert copy.path.name in words
    assert "Can't locate revision" not in words
    assert version(old_database) == "9999"


def test_the_copy_made_before_an_update_comes_back_on_the_older_enzo(
    old_database: Db, folders: backup.Folders, home: Path
) -> None:
    """Going back a version: the older Enzo puts the copy over what the newer one changed."""
    copy = backup.before_update(old_database.url, folders)
    assert copy is not None
    run(old_database.plain, "UPDATE alembic_version SET version_num = '9999'")  # a newer Enzo's
    run(old_database.plain, "CREATE TABLE from_a_newer_enzo (id int)")
    run(old_database.plain, "UPDATE conversations SET title = 'Changed since'")

    with pytest.raises(backup.BackupError, match="--replace"):
        backup.restore(copy.path, old_database.url, folders, ports=[])
    assert version(old_database) == "9999"

    done = backup.restore(copy.path, old_database.url, folders, replace=True, ports=[])

    assert run(old_database.plain, "SELECT title FROM conversations") == "Trip to Lisbon"
    assert run(old_database.plain, "SELECT to_regclass('from_a_newer_enzo')") is None
    assert (
        version(old_database)
        == ScriptDirectory.from_config(alembic_config(old_database.url)).get_current_head()
    )
    assert done.safety is not None  # what the newer Enzo had is kept too


class _StopError(Exception):
    pass


def test_the_gateway_says_the_backup_in_one_line_then_migrates(
    old_database: Db,
    folders: backup.Folders,
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from enzo import cli  # noqa: PLC0415

    ran: list[str] = []

    def upgrade(url: str) -> None:
        ran.append(url)
        raise _StopError

    monkeypatch.setattr(cli, "_backup_folders", lambda: folders)
    monkeypatch.setattr(migrate, "upgrade", upgrade)
    monkeypatch.setattr("enzo.logs.configure", lambda **_: None)
    with pytest.raises(_StopError):
        cli.serve_gateway(managed=False)
    said = capsys.readouterr().err.strip().splitlines()
    assert len(said) == 1
    assert said[0].startswith("Enzo ")
    assert "changes its database on this start: backed it up first to" in said[0]
    assert ran == [old_database.url]  # the migration runs only after the backup


def test_the_gateway_stops_before_migrating_when_the_backup_fails(
    old_database: Db,
    folders: backup.Folders,
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from enzo import cli  # noqa: PLC0415

    def refused(_url: str, _folders: backup.Folders) -> None:
        msg = "Enzo backs its database up first, but the backup failed. Nothing was changed."
        raise backup.BackupError(msg)

    ran: list[str] = []
    monkeypatch.setattr(cli, "_backup_folders", lambda: folders)
    monkeypatch.setattr(backup, "before_update", refused)
    monkeypatch.setattr(migrate, "upgrade", ran.append)
    monkeypatch.setattr("enzo.logs.configure", lambda **_: None)
    assert cli.serve_gateway(managed=False) == 1
    assert "Nothing was changed" in capsys.readouterr().err
    assert ran == []
    assert version(old_database) == _behind_head()


#: The settings files that 0.4.1 takes back: its restore refuses a backup that holds any other.
TAKEN_BY_0_4_1 = (
    "skills",
    "about.md",
    "persona.json",
    "persona.md",
    "brief.json",
    "memory.json",
    "feed.json",
    "phone.json",
    "mcp-servers.json",
)


def test_the_enzo_that_was_updated_takes_the_copy_back(
    old_database: Db, folders: backup.Folders, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (folders.config / "home.json").write_text('{"connect": {}}')
    (folders.config / "quiet.json").write_text('{"start": "22:00"}')
    (folders.config / "feed.json").write_text('{"seen": 1}')
    copy = backup.before_update(old_database.url, folders)
    assert copy is not None
    (folders.config / "feed.json").write_text('{"seen": 2}')
    monkeypatch.setitem(backup._PARTS, backup.CONFIG, TAKEN_BY_0_4_1)  # 0.4.1 reads it

    backup.restore(copy.path, old_database.url, folders, replace=True, ports=[])

    assert (folders.config / "feed.json").read_text() == '{"seen": 1}'
    # Not in the copy, and still where they were.
    assert (folders.config / "home.json").read_text() == '{"connect": {}}'
    assert (folders.config / "quiet.json").read_text() == '{"start": "22:00"}'
