"""Back up everything that is the user's, and put it back (EZ-02, ADR 0068).

One ``.tar.gz`` holds Enzo's database (a ``pg_dump``), the Enzo folder, the long results and
pictures Enzo keeps beside chats, the user's playbooks and their own settings, and a manifest
(``backup.json``) with each file's SHA-256 and the database's migration. It never holds the vault,
keys, tokens or sign-ins: accounts are signed in again after a restore.

A restore checks the whole archive before it changes anything: names that could land outside the
folders, a file that is missing, extra or changed, and a backup made by a newer Enzo are refused.
"""

import asyncio
import contextlib
import errno
import fcntl
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import tarfile
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path, PurePosixPath
from typing import IO

from alembic.config import Config
from alembic.script import ScriptDirectory
from alembic.util.exc import CommandError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from enzo import __version__, launcher
from enzo.config import Settings
from enzo.deploy.move import Counts, MoveError, counts, dump_args, libpq, pg_env, tool
from enzo.paths import private_dir, shown
from enzo.redact import redact
from enzo.store.reach import plainly

FORMAT = 1
MANIFEST = "backup.json"
DUMP = "enzo.dump"
#: Where each part lives in the archive.
WORKSPACE, DATA, CONFIG = "workspace", "data", "config"
#: Beside chats in the data folder: long results kept as files, and the pictures chats show.
DATA_PARTS = ("context", "images")
#: The user's own settings. Never the vault, `connections.json` (accounts, signed in again),
#: `setup.json` (the guided setup runs again to sign in) or the install's own id.
CONFIG_PARTS = (
    "skills",
    "about.md",
    "persona.json",
    "persona.md",
    "brief.json",
    "memory.json",
    "feed.json",
    "home.json",
    "quiet.json",
    "phone.json",
    "mcp-servers.json",
)
NAME = re.compile(r"(enzo-\d{4}-\d{2}-\d{2}-\d{4})(?:-(\d+))?\.tar\.gz")
#: A backup being written: its own name per run, so two runs at once never share one.
PARTIAL = re.compile(r"\.enzo-backup-.+\.part")
#: A restored file written beside its place, until the database is in (``_stage``).
STAGED = ".enzo-restore-"
#: In the settings folder while a restore changes things: what to finish if it is cut (``settle``).
PENDING = "restore.pending"
#: The lock a backup holds in its folder while publishing and removing (`_locked`).
LOCK = ".enzo-backup.lock"
#: Tries when files change while a backup is made (the dump and the files must agree).
TRIES = 3
KEY_SIZE = 32
#: This Enzo's secret for marking its own backups (ADR 0086): in the settings folder, never in one.
KEY_FILE = "backup.key"
ACCOUNTS_NOTE = (
    "Accounts and saved website logins are not in the backup: add them again after a restore."
)
#: Where Enzo backs itself up before a new version changes the database (ADR 0068): inside the
#: usual folder, so `enzo backup --keep` never removes these and these never remove the user's.
BEFORE_UPDATES = "before-updates"
#: How many of those stay: the one just made and the one before it.
KEEP_BEFORE_UPDATES = 2
#: Where the daily ones go, and how many stay (ADR 0124).
AUTOMATIC = "automatic"
KEEP_AUTOMATIC = 3
#: Those together may take at most this share of the free room: nobody asked for them.
AUTOMATIC_SHARE = 0.1
#: Room left free beyond what the backup needs, so it never fills the drive.
SPARE = 50 * 1024 * 1024


class BackupError(Exception):
    """Why nothing was written or changed. Shown to the user as is."""


@dataclass(frozen=True, slots=True)
class Folders:
    """Where this Enzo keeps what a backup holds."""

    workspace: Path
    data: Path
    config: Path


@dataclass(slots=True)
class Made:
    path: Path
    size: int
    counts: Counts
    files: int
    #: Settings left out because they look like they hold a key.
    left_out: list[str] = field(default_factory=list)
    removed: list[Path] = field(default_factory=list)
    #: Notes folders Enzo could search: never in a backup (ADR 0077), so the user is told.
    notes: int = 0
    #: The drive shows the file as readable by others and ignored making it owner-only (a FAT32
    #: or exFAT stick mounted for everyone).
    shared: bool = False

    def words(self) -> list[str]:
        lines = [
            f"Backed up to {shown(self.path)} ({_size(self.size)}).",
            f"It holds {self.counts.words()}, and {_n(self.files, 'file')}.",
        ]
        if self.shared:
            lines.append(
                "This drive does not keep files private: anyone who can use this drive can read"
                " the backup. Keep the drive to yourself, or back up to a folder on your computer."
            )
        lines += [f"Left out {name}: it looks like it holds a key." for name in self.left_out]
        if self.removed:
            lines.append(f"Removed {_n(len(self.removed), 'older backup')}.")
        if self.notes:
            lines.append(_notes_note(self.notes, after_restore=True))
        lines.append(ACCOUNTS_NOTE)
        return lines


@dataclass(slots=True)
class Restored:
    counts: Counts
    files: int
    safety: Path | None
    #: Notes folders the backup's Enzo could search, left out of it (ADR 0077).
    notes: int = 0
    #: When the backup was made; None when it does not say.
    made_at: datetime | None = None

    def words(self) -> list[str]:
        lines = [f"Restored {self.counts.words()}, and {_n(self.files, 'file')}."]
        if self.made_at is not None:
            lines.append(
                f"Enzo is as it was on {self.made_at.astimezone():%-d %B %Y at %H:%M}: what you "
                "deleted or asked Enzo to forget since then is back."
            )
        if self.safety is not None:
            lines.append(f"What was here before is in {shown(self.safety)}.")
        if self.notes:
            lines.append(_notes_note(self.notes, after_restore=False))
        lines.append("Sign in to your accounts again: enzo, then /login (or Accounts on the web).")
        return lines


def _notes_note(count: int, *, after_restore: bool) -> str:
    """Notes folders stay on the machine that granted them: say so, and how to add them back."""
    them = "it" if count == 1 else "them"
    when = " after a restore" if after_restore else ""
    return (
        f"Notes folders are not in a backup: add the {_n(count, 'folder')} again{when} "
        f"if you want Enzo to search {them} (enzo notes add FOLDER)."
    )


def default_folder() -> Path:
    return Path.home() / "Enzo-backups"


def before_updates_folder() -> Path:
    return default_folder() / BEFORE_UPDATES


def automatic_folder() -> Path:
    return default_folder() / AUTOMATIC


def newest_before_update() -> Path | None:
    """The newest backup Enzo made by itself before an update, or None."""
    return newest_in(before_updates_folder())


def newest_in(folder: Path) -> Path | None:
    if not folder.is_dir():
        return None
    found = sorted(
        (p.stat().st_mtime, p.name, p)
        for p in folder.iterdir()
        if p.is_file() and NAME.fullmatch(p.name)
    )
    return found[-1][2] if found else None


def before_update(url: str, folders: Folders, *, to: Path | None = None) -> Made | None:
    """When this Enzo is about to change a database an older Enzo made (it has migrations the
    database lacks), back it up first, as `enzo backup` does, into ``~/Enzo-backups/
    before-updates``, keeping the last two there. None when the migrations will change nothing.
    Raises :class:`BackupError`, having changed nothing, when there is too little room or the
    backup fails: the database must not change without a copy to go back to."""
    if not _behind(url):
        return None
    target = _own_folder(to or before_updates_folder())
    need = _needs(url, folders, target)
    free = shutil.disk_usage(target).free
    if free < need + SPARE:
        msg = (
            f"Enzo {__version__} changes its database on this start and backs it up first, but"
            f" {shown(target)} has {_size(free)} free and the backup needs about"
            f" {_size(need + SPARE)}. Nothing was changed. Free some space, then start Enzo again."
        )
        raise BackupError(msg)
    try:
        return make(url, folders, to=target, keep=KEEP_BEFORE_UPDATES)
    except (BackupError, OSError) as e:
        msg = (
            f"Enzo {__version__} changes its database on this start and backs it up first, but"
            f" the backup failed: {e} Nothing was changed."
        )
        raise BackupError(msg) from e


def automatic(url: str, folders: Folders, *, to: Path | None = None) -> Made:
    """The backup Enzo makes by itself each day (``enzo.auto_backup``), keeping the last few.
    Raises :class:`BackupError` when they would take too much of the drive's free room."""
    target = _own_folder(to or automatic_folder())
    for path in target.iterdir():  # only one runs at a time here: these are of one that was killed
        if PARTIAL.fullmatch(path.name):
            path.unlink(missing_ok=True)
    need = KEEP_AUTOMATIC * _needs(url, folders, target)
    free = shutil.disk_usage(target).free
    if need > free * AUTOMATIC_SHARE:
        msg = (
            f"The last {KEEP_AUTOMATIC} daily backups could take {_size(need)}, and this drive has"
            f" {_size(free)} free. Run `enzo backup --to` with a folder on a bigger drive."
        )
        raise BackupError(msg)
    return make(url, folders, to=target, keep=KEEP_AUTOMATIC)


def _own_folder(folder: Path) -> Path:
    """A folder inside ``~/Enzo-backups``, both private: made only as a parent, everyone on the
    computer could open the outer one."""
    if folder.parent == default_folder() and not default_folder().exists():
        _folder(default_folder())
    return _folder(folder.expanduser().resolve())


def _needs(url: str, folders: Folders, target: Path) -> int:
    """The most a backup can take: the database and the files, before they are packed."""
    return _database_bytes(url) + sum(p.stat().st_size for p, _ in _listing(folders, target)[0])


def _behind(url: str) -> bool:
    """Whether the database has a migration this Enzo knows that is not its newest. A new
    database (no migration yet) and one a newer Enzo made are not: the first holds nothing yet,
    the second is refused before anything runs (``enzo.store.migrate``)."""
    current = _migration_if_any(url)
    if current is None:
        return False
    config = Config()
    config.set_main_option("script_location", str(resources.files("enzo") / "migrations"))
    scripts = ScriptDirectory.from_config(config)
    try:
        known = scripts.get_revision(current) is not None
    except CommandError:
        return False
    return known and current not in scripts.get_heads()


def _migration_if_any(url: str) -> str | None:
    async def read() -> str | None:
        engine = create_async_engine(url, poolclass=NullPool, hide_parameters=True)
        try:
            async with engine.connect() as conn:
                if await conn.scalar(text("SELECT to_regclass('public.alembic_version')")) is None:
                    return None
                row = (await conn.execute(text("SELECT version_num FROM alembic_version"))).first()
                return None if row is None else str(row[0])
        finally:
            await engine.dispose()

    with plainly(url):
        return asyncio.run(read())


def _database_bytes(url: str) -> int:
    async def read() -> int:
        engine = create_async_engine(url, poolclass=NullPool, hide_parameters=True)
        try:
            async with engine.connect() as conn:
                size = await conn.scalar(text("SELECT pg_database_size(current_database())"))
                return int(size or 0)
        finally:
            await engine.dispose()

    return asyncio.run(read())


def make(
    url: str,
    folders: Folders,
    *,
    to: Path | None = None,
    keep: int | None = None,
    now: datetime | None = None,
) -> Made:
    """Write a backup into ``to`` (``~/Enzo-backups``); with ``keep``, remove older backups this
    command made beyond that many."""
    if keep is not None and keep < 1:
        msg = "--keep needs at least 1: it would remove the backup just made."
        raise BackupError(msg)
    target = _folder((to or default_folder()).expanduser().resolve())
    settle(url, folders)  # never half of a restore that was cut
    migration = _migration(url)
    notes = _notes(url)
    for _ in range(TRIES):
        packed = _pack(url, folders, target, migration, notes)
        if packed is not None:
            break
    else:
        msg = "Enzo's files kept changing while the backup was made: try again in a moment."
        raise BackupError(msg)
    partial, files, left_out = packed
    try:
        with _locked(target):
            path = _publish(partial, target, now or datetime.now(UTC).astimezone())
            path.chmod(0o600)
            made = Made(
                path=path,
                size=path.stat().st_size,
                counts=counts(url),
                files=len(files) - 1,
                left_out=left_out,
                notes=notes,
                shared=bool(path.stat().st_mode & 0o077),
            )
            if keep is not None:
                made.removed = _prune(target, keep, path)
    finally:  # a lock that cannot be taken, or a failed publish, leaves no hidden archive
        partial.unlink(missing_ok=True)
    return made


def _folder(folder: Path) -> Path:
    """The folder backups go in, made private; a file or a folder that can't be made is said."""
    if folder.exists() and not folder.is_dir():
        msg = f"{shown(folder)} is a file: --to takes the folder to put backups in."
        raise BackupError(msg)
    try:
        return private_dir(folder)
    except OSError as e:
        msg = f"Enzo could not use {shown(folder)} for backups: {e.strerror or e}."
        raise BackupError(msg) from e


@contextlib.contextmanager
def _locked(folder: Path) -> Iterator[None]:
    """Serialize publishing a backup or key and pruning old backups. Every run locks the same
    file because some filesystems refuse to lock a directory (SMB shares on macOS)."""
    handle = os.open(folder / LOCK, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield
    finally:
        os.close(handle)  # closing releases the lock


def _pack(
    url: str, folders: Folders, target: Path, migration: str | None, notes: int = 0
) -> tuple[Path, dict[str, dict[str, str | int]], list[str]] | None:
    """One try: the files are listed before the dump and again after packing; None when any
    changed meanwhile (a Library item moved while its row was dumped), so the dump and the
    files always describe the same moment."""
    found, left_out = _listing(folders, target)
    before = _stamps(found)
    files: dict[str, dict[str, str | int]] = {}
    handle, name = tempfile.mkstemp(dir=target, prefix=".enzo-backup-", suffix=".part")
    os.close(handle)
    partial = Path(name)
    try:
        with tempfile.TemporaryDirectory(prefix="enzo-backup-") as tmp:
            dump = Path(tmp) / DUMP
            _dump(url, dump)
            with tarfile.open(partial, "w:gz") as tar:
                _add(tar, dump, DUMP, files)
                for path, arcname in found:
                    _add(tar, path, arcname, files)
                manifest: dict[str, object] = {
                    "format": FORMAT,
                    "enzo": __version__,
                    "migration": migration,
                    "made_at": datetime.now(UTC).isoformat(),
                    "files": files,
                    "notes_folders": notes,  # a count only: the folders stay here (ADR 0077)
                }
                manifest["mark"] = _mark(_key(folders), manifest)
                _add_bytes(tar, MANIFEST, json.dumps(manifest, indent=2).encode())
        if _stamps(_listing(folders, target)[0]) != before:
            partial.unlink()
            return None
    except FileNotFoundError:  # a file went away while it was packed
        partial.unlink(missing_ok=True)
        return None
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    return partial, files, left_out


#: A drive that cannot hard-link (exFAT, FAT32 on a USB stick) says so with one of these.
_NO_LINKS = {errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS}


def _publish(partial: Path, target: Path, now: datetime) -> Path:
    """The backup under a name no other backup has: a hard link never replaces a file, so a
    backup made at the same minute gets the next number. Where the drive has no hard links,
    the name is taken first (an exclusive create), then the archive is moved onto it."""
    while True:
        path = _free_name(target, now)
        try:
            os.link(partial, path)
        except FileExistsError:
            continue
        except OSError as e:
            if e.errno not in _NO_LINKS:
                raise
            try:
                os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            except FileExistsError:
                continue
            os.replace(partial, path)
        return path


def restore(
    archive: Path,
    url: str,
    folders: Folders,
    *,
    replace: bool = False,
    safety_to: Path | None = None,
    ports: list[int] | None = None,
    trust: bool = False,
) -> Restored:
    """Put a backup back. The archive is checked whole first; over an Enzo that holds anything,
    only with ``replace``, after a backup of what is there now. Never under a running gateway
    (``ports``: where one would answer; this machine's by default). A backup this Enzo did not
    make (no mark, a wrong one, another computer's) is refused unless ``trust`` (ADR 0086)."""
    from enzo.store.migrate import newer, upgrade  # noqa: PLC0415 - pulls in the store

    with tempfile.TemporaryDirectory(prefix="enzo-restore-") as tmp:
        root = Path(tmp)
        manifest = _unpack(archive, root)  # first: a wrong file is no reason to stop Enzo
        for port in _gateway_ports() if ports is None else ports:
            if launcher.health(port) is not None:
                msg = (
                    "Enzo is running: stop it first (quit the apps, then enzo stop), then restore."
                )
                raise BackupError(msg)
        if not trust and not _is_ours(folders, manifest):
            raise BackupError(_NOT_OURS.format(file=shown(archive)))
        _check_places(folders, manifest)
        settle(url, folders)  # an earlier restore that was cut
        with plainly(url):
            going_back = newer(url) is not None
        if not going_back:  # what a newer Enzo left can't be migrated, only replaced
            upgrade(url)  # a fresh database gets its tables first, so it can be counted
        held = _held(url, folders, manifest)
        safety = None
        if held is not None:
            if not replace:
                msg = (
                    f"This Enzo already has {held}, so nothing was restored. "
                    "To replace it, run again with --replace (what is here is backed up first)."
                )
                raise BackupError(msg)
            safety = make(url, folders, to=safety_to).path
        with _pending(url, folders) as pending:
            files = _stage(root, folders, manifest, pending)
            _load(url, root / DUMP, pending)
        upgrade(url)
        notes = manifest.get("notes_folders")
        notes = notes if type(notes) is int and notes > 0 else 0
        return Restored(
            counts=counts(url),
            files=files,
            safety=safety,
            notes=notes,
            made_at=_made_at(manifest),
        )


def _made_at(manifest: dict[str, object]) -> datetime | None:
    try:
        found = datetime.fromisoformat(str(manifest.get("made_at")))
    except ValueError:
        return None
    return found if found.tzinfo else None


_NOT_OURS = (
    "This backup was not made by Enzo on this computer, so Enzo cannot tell what is in it. "
    "A backup holds settings and a database that can run programs on this computer with your "
    "access (a connector's command, the database's own code), so restoring someone else's "
    "backup is like running their program. Restore it only if you made it yourself, on your "
    "own computer: enzo restore {file} --trust (nothing was changed)."
)


def _key(folders: Folders, *, create: bool = True) -> bytes | None:
    """This Enzo's backup key: 32 random bytes in a private file, made on the first backup."""
    path = private_dir(folders.config) / KEY_FILE if create else folders.config / KEY_FILE
    while True:
        try:
            found = path.read_bytes()
        except FileNotFoundError:
            if not create:
                return None
        else:
            if len(found) == KEY_SIZE:
                return found
            msg = f"{shown(path)} is not a backup key (damaged): move it away and try again."
            raise BackupError(msg)
        # Readers only see the complete key. The lock makes replace atomic among writers even on
        # filesystems without hard links; the key is prepared before taking the lock.
        handle, temp = tempfile.mkstemp(prefix=f".{KEY_FILE}-", dir=path.parent)
        try:
            with os.fdopen(handle, "wb") as out:
                out.write(secrets.token_bytes(KEY_SIZE))
            with _locked(path.parent):
                if not path.exists():
                    os.replace(temp, path)
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(temp)


def _mark(key: bytes | None, manifest: dict[str, object]) -> str:
    """HMAC-SHA256 over the manifest without its mark. The manifest pins every file's SHA-256, so
    the mark covers the whole content."""
    assert key is not None  # noqa: S101 - callers pass the made key
    body = {k: v for k, v in manifest.items() if k != "mark"}
    return hmac.new(key, json.dumps(body, sort_keys=True).encode(), hashlib.sha256).hexdigest()


def _is_ours(folders: Folders, manifest: dict[str, object]) -> bool:
    key = _key(folders, create=False)
    given = manifest.get("mark")
    if key is None or not isinstance(given, str):
        return False
    return hmac.compare_digest(given, _mark(key, manifest))


def _gateway_ports() -> list[int]:
    from enzo.deploy.service import recorded_port  # noqa: PLC0415

    ports = [Settings().port]
    if (own := recorded_port()) is not None:
        ports.append(own)
    return ports


# --- making ---


def _sources(folders: Folders) -> Iterator[tuple[Path, str]]:
    yield folders.workspace, WORKSPACE
    for part in DATA_PARTS:
        yield folders.data / part, f"{DATA}/{part}"
    for part in CONFIG_PARTS:
        yield folders.config / part, f"{CONFIG}/{part}"


def _private_config_file(path: Path, config: Path) -> bool:
    name = path.name
    return (
        name in (KEY_FILE, LOCK, PENDING, "logins.vault")
        or name.startswith((f".{KEY_FILE}-", ".logins.vault."))
    ) and path.parent.resolve() == config


def _listing(folders: Folders, target: Path) -> tuple[list[tuple[Path, str]], list[str]]:
    """Every file a backup holds, and the settings left out: any of them (a playbook too) that
    looks like it holds a key."""
    found: list[tuple[Path, str]] = []
    left_out: list[str] = []
    config = folders.config.resolve()
    for source, arcname in _sources(folders):
        for path, name in _walk(source, arcname, target):
            if _private_config_file(path, config):
                continue
            if name.startswith(f"{CONFIG}/") and _holds_key(path):
                left_out.append(name.removeprefix(f"{CONFIG}/"))
                continue
            found.append((path, name))
    return found, left_out


def _stamps(found: list[tuple[Path, str]]) -> list[tuple[str, int, int]]:
    stamps = []
    for path, name in found:
        try:
            found_stat = path.stat()
        except FileNotFoundError:
            stamps.append((name, -1, -1))
            continue
        stamps.append((name, found_stat.st_size, found_stat.st_mtime_ns))
    return stamps


def _holds_key(path: Path) -> bool:
    try:
        words = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return True
    return redact(words) != words


def _walk(source: Path, arcname: str, target: Path) -> Iterator[tuple[Path, str]]:
    """Regular files only, in a stable order: links, sockets and the backups themselves stay out.
    The backup folder's own tree is left out only when it is a folder inside ``source``; when it
    is ``source`` itself or holds it (``--to ~/Enzo``, ``--to ~``), only backups are."""
    if source.is_symlink():
        return
    if source.is_file():
        yield source, arcname
        return
    if not source.is_dir():
        return
    inside = target != source and target.is_relative_to(source)
    for path in sorted(source.rglob("*")):
        if inside and path.is_relative_to(target):
            continue
        if path.parent == target and (
            NAME.fullmatch(path.name) or PARTIAL.fullmatch(path.name) or path.name == LOCK
        ):
            continue
        if path.is_symlink() or not path.is_file() or path.name.startswith(STAGED):
            continue
        if any(p.is_symlink() for p in path.relative_to(source).parents if p != Path()):
            continue
        yield path, f"{arcname}/{path.relative_to(source).as_posix()}"


class _Hashing:
    """Hashes exactly the bytes tar reads, so a file changing mid-backup cannot mismatch."""

    def __init__(self, handle: IO[bytes]) -> None:
        self.handle = handle
        self.sha = hashlib.sha256()

    def read(self, size: int = -1) -> bytes:
        data = self.handle.read(size)
        self.sha.update(data)
        return data


def _add(
    tar: tarfile.TarFile, path: Path, name: str, files: dict[str, dict[str, str | int]]
) -> None:
    with path.open("rb") as handle:
        info = tarfile.TarInfo(name)
        info.size = os.fstat(handle.fileno()).st_size
        info.mode = os.fstat(handle.fileno()).st_mode & 0o755
        info.mtime = int(path.stat().st_mtime)
        reader = _Hashing(handle)
        tar.addfile(info, reader)
    files[name] = {"sha256": reader.sha.hexdigest(), "size": info.size}


def _add_bytes(tar: tarfile.TarFile, name: str, data: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    info.mode = 0o600
    info.mtime = int(datetime.now(UTC).timestamp())
    tar.addfile(info, io.BytesIO(data))


def _dump(url: str, out: Path) -> None:
    try:
        args = dump_args(url, out)
    except MoveError as e:
        raise BackupError(str(e)) from e
    done = subprocess.run(  # noqa: S603 - Postgres's own tool, fixed arguments
        args,
        capture_output=True,
        text=True,
        check=False,
        env=pg_env(url),
    )
    if done.returncode != 0:
        msg = f"Could not read Enzo's database: {done.stderr.strip()[-300:]}"
        raise BackupError(msg)


def _notes(url: str) -> int:
    """How many notes folders this Enzo can search (none before migration 0034)."""

    async def read() -> int:
        engine = create_async_engine(url, poolclass=NullPool, hide_parameters=True)
        try:
            async with engine.connect() as conn:
                found = await conn.scalar(text("SELECT to_regclass('public.note_folders')"))
                if found is None:
                    return 0
                return int(await conn.scalar(text("SELECT count(*) FROM note_folders")) or 0)
        finally:
            await engine.dispose()

    return asyncio.run(read())


def _migration(url: str) -> str | None:
    async def read() -> str | None:
        engine = create_async_engine(url, poolclass=NullPool, hide_parameters=True)
        try:
            async with engine.connect() as conn:
                row = (await conn.execute(text("SELECT version_num FROM alembic_version"))).first()
                return None if row is None else str(row[0])
        finally:
            await engine.dispose()

    with plainly(url):  # the first look at the database: a wrong ENZO_DATABASE_URL, in words
        return asyncio.run(read())


def _free_name(folder: Path, now: datetime) -> Path:
    """The minute's name, or the number after the highest one taken: never a lower number an
    earlier backup left free, so within a minute a higher number is always the newer backup."""
    stem = f"enzo-{now:%Y-%m-%d-%H%M}"
    taken = [
        int(name[2] or 1)
        for p in folder.iterdir()
        if (name := NAME.fullmatch(p.name)) and name[1] == stem
    ]
    return folder / (f"{stem}-{max(taken) + 1}.tar.gz" if taken else f"{stem}.tar.gz")


def _prune(folder: Path, keep: int, made: Path) -> list[Path]:
    """Older backups this command made (by their name), beyond ``keep``. Nothing else. The one
    just ``made`` always stays: a drive with a coarse clock (FAT32: two seconds) can give two
    backups the same time, so ties go by the name's number (``-2`` is after none)."""
    ours = sorted(
        (p.stat().st_mtime, name[1], int(name[2] or 1), p)
        for p in folder.iterdir()
        if p != made and p.is_file() and (name := NAME.fullmatch(p.name))
    )
    gone = [p for *_, p in ours[: max(0, len(ours) - (keep - 1))]]
    for path in gone:
        path.unlink()
    return gone


# --- restoring ---


def _in_folder(folder: Path) -> str:
    """A folder given where a backup goes: name its newest backup, ordered as ``_prune`` does."""
    ours = sorted(
        (p.stat().st_mtime, name[1], int(name[2] or 1), p)
        for p in folder.iterdir()
        if p.is_file() and (name := NAME.fullmatch(p.name))
    )
    if not ours:
        return f"{shown(folder)} is a folder with no Enzo backup in it."
    return f"{shown(folder)} is a folder. Name a backup in it: its newest is {shown(ours[-1][-1])}."


def _unpack(archive: Path, root: Path) -> dict[str, object]:
    """Every name checked before any byte is written, then every file against the manifest."""
    if archive.is_dir():
        raise BackupError(_in_folder(archive))
    if not archive.exists():
        msg = f"There is no file at {shown(archive)}."
        raise BackupError(msg)
    try:
        with tarfile.open(archive, "r:gz") as tar:
            members = tar.getmembers()
            for member in members:
                _check_name(member)
            tar.extractall(root, filter="data")  # a second guard: nothing outside root
    except (tarfile.TarError, OSError, EOFError) as e:
        msg = f"{shown(archive)} is not an Enzo backup that can be read ({e})."
        raise BackupError(msg) from e
    try:
        manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        msg = f"{shown(archive)} has no readable manifest: it is not an Enzo backup."
        raise BackupError(msg) from e
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        msg = "This backup was made in a format this Enzo does not read."
        raise BackupError(msg)
    _check_migration(manifest.get("migration"), manifest.get("enzo"))
    _check_files(root, manifest.get("files"))
    return manifest


def _check_name(member: tarfile.TarInfo) -> None:
    name = PurePosixPath(member.name)
    allowed = (DUMP, MANIFEST, WORKSPACE, DATA, CONFIG)
    if (
        name.is_absolute()
        or ".." in name.parts
        or "\\" in member.name
        or not name.parts
        or name.parts[0] not in allowed
        or (
            len(name.parts) > 1 and name.parts[1] not in _PARTS.get(name.parts[0], (name.parts[1],))
        )
        or not (member.isfile() or member.isdir())
    ):
        msg = f"This backup holds an entry that is not allowed ({member.name!r}): nothing changed."
        raise BackupError(msg)


#: What a backup may hold under data/ and config/: only what it is made from, never the vault,
#: the account index or anything else a substituted archive could put there.
_PARTS = {DATA: DATA_PARTS, CONFIG: CONFIG_PARTS}


def _check_migration(migration: object, made_by: object) -> None:
    if migration is None:
        return
    config = Config()
    config.set_main_option("script_location", str(resources.files("enzo") / "migrations"))
    scripts = ScriptDirectory.from_config(config)
    try:
        known = scripts.get_revision(str(migration)) is not None
    except CommandError:
        known = False
    if not known:
        msg = (
            f"This backup was made by a newer Enzo ({made_by}). Update first: enzo update, "
            "then restore again."
        )
        raise BackupError(msg)


def _check_files(root: Path, files: object) -> None:
    if not isinstance(files, dict) or DUMP not in files:
        msg = "This backup's manifest lists no database: nothing changed."
        raise BackupError(msg)
    present = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()} - {MANIFEST}
    if present != set(files):
        msg = "This backup was changed after it was made (files added or missing): nothing changed."
        raise BackupError(msg)
    for name, meta in files.items():
        data = (root / name).read_bytes()
        if not isinstance(meta, dict) or hashlib.sha256(data).hexdigest() != meta.get("sha256"):
            msg = f"{name} in this backup was changed after it was made: nothing changed."
            raise BackupError(msg)


@dataclass(slots=True)
class _Pending:
    """What a running restore changes, on record before it does: its token, which the database
    gets in the same transaction as the backup's data, then each file's place."""

    token: str
    record: IO[str]
    count: int = 0

    def add(self, dest: Path) -> Path:
        self.record.write(json.dumps(str(dest)) + "\n")
        self.record.flush()
        self.count += 1
        return _temp(dest, self.token, self.count)


def _temp(dest: Path, token: str, number: int) -> Path:
    return dest.parent / f"{STAGED}{token}-{number}"


def _load(url: str, dump: Path, pending: _Pending) -> None:
    """Empty the database and load the dump in one transaction: if anything fails, what was
    there stays. The restore's token goes in with it, as the schema's comment (``settle``)."""
    try:
        pg_restore, psql = tool("pg_restore"), tool("psql")
    except MoveError as e:
        raise BackupError(str(e)) from e
    script = dump.with_suffix(".sql")
    steps = [
        [pg_restore, "--no-owner", "--no-privileges", "-f", str(script), str(dump)],
        [
            psql,
            "-X",
            "-q",
            "-v",
            "ON_ERROR_STOP=1",
            "--single-transaction",
            "-c",
            "DROP SCHEMA public CASCADE",
            "-c",
            "CREATE SCHEMA public",
            "-f",
            str(script),
            "-c",
            f"COMMENT ON SCHEMA public IS '{pending.token}'",
            libpq(url),
        ],
    ]
    for step in steps:
        # The tools hold the record's lock too: a restore that is killed leaves them running, and
        # nothing may settle it before they end.
        done = subprocess.run(  # noqa: S603 - Postgres's own tools, fixed arguments
            step,
            capture_output=True,
            text=True,
            check=False,
            env=pg_env(url),
            pass_fds=(pending.record.fileno(),),
        )
        if done.returncode != 0:
            msg = f"The backup's database could not be loaded: {done.stderr.strip()[-300:]}"
            raise BackupError(msg)


def _destinations(
    folders: Folders, manifest: dict[str, object]
) -> Iterator[tuple[str, Path, Path]]:
    """Each file of the backup: its name, the folder it goes back into, and where."""
    files = manifest.get("files")
    assert isinstance(files, dict)  # noqa: S101 - checked in _check_files
    config = folders.config.resolve()
    for name in sorted(files):
        if name == DUMP:
            continue
        part, _, rest = name.partition("/")
        base = {WORKSPACE: folders.workspace, DATA: folders.data, CONFIG: folders.config}[part]
        dest = base / rest
        if not _private_config_file(dest, config):
            yield name, base, dest


def _check_places(folders: Folders, manifest: dict[str, object]) -> None:
    """Before anything changes: every file can go back where it was. A folder on the way that is
    a link (it would write outside), a file where a folder is needed, or a folder where the backup
    has a file, refuses the whole restore."""
    for name, base, dest in _destinations(folders, manifest):
        rel = dest.relative_to(base).parts
        for depth in range(1, len(rel)):
            on_the_way = base.joinpath(*rel[:depth])
            if on_the_way.is_symlink():
                msg = f"{shown(on_the_way)} is a link to another place: nothing was restored."
                raise BackupError(msg)
            if on_the_way.exists() and not on_the_way.is_dir():
                msg = (
                    f"{shown(on_the_way)} is a file, but the backup has a folder there "
                    f"({name}): move it away, then restore again. Nothing was restored."
                )
                raise BackupError(msg)
        if dest.is_dir() and not dest.is_symlink():
            msg = (
                f"{shown(dest)} is a folder, but the backup has a file there: move it away, then "
                "restore again. Nothing was restored."
            )
            raise BackupError(msg)


def _held(url: str, folders: Folders, manifest: dict[str, object]) -> str | None:
    """What a restore would replace, in words; None when this Enzo holds nothing at all."""
    before = counts(url)
    if not before.empty:
        return before.words()
    if _any_rows(url):
        return "saved things (ideas, people, Library items or others)"
    replaced = sum(dest.exists() for _name, _base, dest in _destinations(folders, manifest))
    return f"{_n(replaced, 'file')} the backup would replace" if replaced else None


def _any_rows(url: str) -> bool:
    """Any row in any of Enzo's tables: a fresh database has none (but its migration's)."""

    async def read() -> bool:
        engine = create_async_engine(url, poolclass=NullPool, hide_parameters=True)
        try:
            async with engine.connect() as conn:
                tables = await conn.execute(
                    text(
                        "SELECT quote_ident(tablename) FROM pg_tables "
                        "WHERE schemaname = 'public' AND tablename <> 'alembic_version'"
                    )
                )
                for (table,) in tables.all():
                    found = await conn.execute(text(f"SELECT EXISTS (SELECT 1 FROM {table})"))  # noqa: S608 - quoted names from the catalog
                    if found.scalar_one():
                        return True
                return False
        finally:
            await engine.dispose()

    return asyncio.run(read())


def _stage(root: Path, folders: Folders, manifest: dict[str, object], pending: _Pending) -> int:
    """Every file written beside its place, to move over it once the database is in: same names
    are replaced, others are left alone. A full disk or a stop while writing leaves the database
    and the files as they were. How many there are."""
    count = 0
    try:
        for name, base, dest in _destinations(folders, manifest):
            workspace = name.partition("/")[0] == WORKSPACE
            if workspace:
                dest.parent.mkdir(parents=True, exist_ok=True)
            else:  # settings and data folders are the user's only, as Enzo makes them
                parts = dest.parent.relative_to(base).parts
                for depth in range(len(parts) + 1):
                    private_dir(base.joinpath(*parts[:depth]))
            temp = pending.add(dest)
            os.close(os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            shutil.copyfile(root / name, temp)
            if workspace:  # as private, or readable by others, as it was
                temp.chmod((root / name).stat().st_mode & 0o755)
            _sync(temp)
            count += 1
        os.fsync(pending.record.fileno())
        _sync(folders.config)
    except OSError as e:
        msg = f"The files could not be put back: {e.strerror or e}. Nothing was restored."
        raise BackupError(msg) from e
    return count


def _sync(path: Path) -> None:
    """On the disk itself, so a power cut after the next step does not lose this one."""
    handle = os.open(path, os.O_RDONLY)
    try:
        os.fsync(handle)
    finally:
        os.close(handle)


@contextlib.contextmanager
def _pending(url: str, folders: Folders) -> Iterator[_Pending]:
    """The record of a restore, locked while it runs, and settled at its end however it ends."""
    path = private_dir(folders.config) / PENDING
    try:
        with os.fdopen(
            os.open(path, os.O_CREAT | os.O_RDWR, 0o600), "r+", encoding="utf-8"
        ) as record:
            _hold(record)
            if os.fstat(record.fileno()).st_nlink == 0:  # another restore just ended
                raise BackupError(_RUNNING)
            record.truncate(0)
            pending = _Pending(secrets.token_hex(16), record)
            record.write(pending.token + "\n")
            record.flush()
            yield pending
    except BaseException:
        with contextlib.suppress(Exception):  # else the next start does it
            settle(url, folders)
        raise
    settle(url, folders)


_DAMAGED = (
    "A restore was cut off, and Enzo's record of it ({file}) is damaged, so Enzo cannot tell which "
    "files are left to put back. Move that file away, then restore the same backup again before "
    "you start Enzo: enzo restore FILE --replace."
)
_RUNNING = "A restore is running: wait for it to end, then try again."


def _hold(record: IO[str]) -> None:
    try:
        fcntl.flock(record, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as e:
        raise BackupError(_RUNNING) from e


def settle(url: str, folders: Folders) -> str | None:
    """Finish a restore, or drop its files: at its end, and at the next start when it was cut (a
    kill, a power cut). The backup's database beside the old Memory.md would read as the user's
    own edits, and Enzo would forget what that file does not list. What it did, in words."""
    path = folders.config / PENDING
    try:
        with path.open(encoding="utf-8", errors="replace") as record:
            _hold(record)
            token, *lines = record.read().split("\n")
            finished = bool(lines) and _token(url) == token
            try:
                # The last piece is what a cut left of a line: that file was not written yet.
                places = [Path(json.loads(line)) for line in lines[:-1]]
            except (ValueError, TypeError) as e:  # damaged since: not Enzo's own lines
                if finished:
                    raise BackupError(_DAMAGED.format(file=shown(path))) from e
                places = []
            staged = [(_temp(dest, token, n), dest) for n, dest in enumerate(places, 1)]
            for temp, dest in staged:
                if not finished:
                    temp.unlink(missing_ok=True)
                elif temp.exists():  # else it was moved before the cut
                    os.replace(temp, dest)
            if finished:
                for folder in {dest.parent for dest in places}:
                    _sync(folder)
            path.unlink(missing_ok=True)
    except FileNotFoundError:
        return None
    except OSError as e:
        msg = (
            f"A restore was cut off, and its files could not be put back: {e.strerror or e} "
            f"({shown(Path(e.filename)) if e.filename else shown(path)}). Fix that, then start "
            "Enzo again: it finishes the restore."
        )
        raise BackupError(msg) from e
    if finished:
        return "A restore was cut off: Enzo finished it."
    return "A restore was cut off before it changed anything: run enzo restore again."


def _token(url: str) -> str | None:
    """The token of the restore this database came from (``_load`` leaves it on the schema)."""

    async def read() -> str | None:
        engine = create_async_engine(url, poolclass=NullPool, hide_parameters=True)
        try:
            async with engine.connect() as conn:
                found = await conn.scalar(
                    text("SELECT obj_description(to_regnamespace('public'), 'pg_namespace')")
                )
                return None if found is None else str(found)
        finally:
            await engine.dispose()

    return asyncio.run(read())


def size_words(size: int) -> str:
    """A file's size as people read it (12.3 MB)."""
    return _size(size)


def _size(size: int) -> str:
    value = float(size)
    for unit in ("bytes", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{int(value)} {unit}" if unit == "bytes" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} bytes"


def _n(count: int, one: str) -> str:
    return f"{count} {one}{'' if count == 1 else 's'}"
