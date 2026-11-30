"""A portable pgvector for the bundled Postgres (ADR 0016 decision 8, ADR 0030).

pixeltable-pgserver builds pgvector with its Makefile's default ``-march=native``, so the library
in each wheel needs whatever the build machine's processor had (AVX-512 in the Linux x64 wheel).
On a computer without it, Postgres dies with "Illegal instruction" (SIGILL) the moment the
extension is created: most AMD PCs before Zen 4, Intel laptops since Alder Lake, many cloud VMs.

So Enzo's release builds pgvector itself, for each platform, without processor-specific flags
(``OPTFLAGS=""``), checks it on an emulated older CPU, attaches it to the GitHub release and pins
each build's SHA-256 in this package (``_release.json``), the same way as the terminal app.

Before the bundled server starts, :func:`ensure` puts the pinned build in place of the wheel's
own: downloaded once into Enzo's data folder, verified, then swapped in atomically (a new file
renamed over the old one: never written in place, which would also change uv's cache, whose
files are hard-linked into the install). When it cannot (offline on the first start, a
read-only install, a copy not built as a release), the bundled server says
``enzo.pgvector = off``: no migration creates the extension and search by meaning stays off,
so Enzo finds things by their words. The wheel's own library is removed where possible, so
nothing can ever load it. The next start tries again.

Developers on their own Postgres (``ENZO_DATABASE_URL``) never come here.
"""

import contextlib
import fcntl
import hashlib
import importlib.metadata
import importlib.util
import os
import platform
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import httpx2

from enzo import __version__, tui
from enzo.paths import private_dir

#: The Postgres major version Enzo runs (pginstall/ in pixeltable-pgserver) and builds for.
POSTGRES = 16
#: The server-wide setting that keeps the extension off; unset means pgvector may be used.
SETTING = "enzo.pgvector"

#: portable: Enzo's build is in place · source: a copy not built as a release (nothing pinned)
#: · mismatch: the bundled Postgres is not the one the release was built for · pending: not
#: in place yet (put there when Enzo starts) · unavailable: could not be fetched or verified
#: · read_only: the install cannot be changed.
type State = Literal["portable", "source", "mismatch", "pending", "unavailable", "read_only"]


class PgvectorError(Exception):
    """Why Enzo's build could not be fetched. The message is shown to the user as is."""


@dataclass(frozen=True, slots=True)
class Build:
    name: str
    sha256: str
    size: int


@dataclass(frozen=True, slots=True)
class Pins:
    """What the release built: one library per platform, for one pixeltable-pgserver."""

    version: str
    pgserver: str
    builds: dict[str, Build]


@dataclass(frozen=True, slots=True)
class Install:
    """The bundled Postgres on disk (pixeltable-pgserver's ``pginstall``)."""

    root: Path
    pgserver: str | None

    @property
    def library(self) -> Path:
        suffix = ".dylib" if platform.system() == "Darwin" else ".so"  # Postgres 16's DLSUFFIX
        return self.root / "lib" / "postgresql" / f"vector{suffix}"

    @property
    def pgvector(self) -> str | None:
        """The pgvector version its SQL files are for (``vector.control``)."""
        control = self.root / "share" / "postgresql" / "extension" / "vector.control"
        try:
            lines = control.read_text(encoding="utf-8").splitlines()
        except OSError:
            return None
        for line in lines:
            key, _, value = line.partition("=")
            if key.strip() == "default_version":
                return value.strip().strip("'")
        return None


@dataclass(frozen=True, slots=True)
class Status:
    usable: bool
    state: State
    #: In plain words, for `enzo doctor` and the log.
    detail: str

    def setting(self) -> str:
        """The SQL that tells every database on the bundled server whether it may use pgvector:
        set for the role Enzo connects as, so new sessions see it at once (no reload)."""
        if self.usable:
            return f"ALTER ROLE CURRENT_USER RESET {SETTING};"
        return f"ALTER ROLE CURRENT_USER SET {SETTING} = 'off';"


def pins() -> Pins | None:
    """The builds this package was released with, or None for a copy not built as a release."""
    meta = tui.release_meta()
    if meta is None or "pgvector" not in meta:
        return None
    raw = meta["pgvector"]
    builds = {target: Build(**build) for target, build in raw["builds"].items()}
    return Pins(version=raw["version"], pgserver=raw["pgserver"], builds=builds)


def bundled() -> Install:
    """Where pixeltable-pgserver's Postgres 16 is, found without starting anything."""
    spec = importlib.util.find_spec("pixeltable_pgserver")
    if spec is None or spec.origin is None:
        msg = "pixeltable-pgserver is not installed, so Enzo has no bundled database."
        raise PgvectorError(msg)
    try:
        version: str | None = importlib.metadata.version("pixeltable-pgserver")
    except importlib.metadata.PackageNotFoundError:
        version = None
    return Install(root=Path(spec.origin).parent / "pginstall", pgserver=version)


def inspect(install: Install, pinned: Pins | None = None) -> Status:
    """What is in place now, changing nothing (for `enzo doctor`)."""
    pinned = pinned if pinned is not None else pins()
    if pinned is None:
        return Status(False, "source", NOT_RELEASE)
    build, problem = _build_for(install, pinned)
    if build is None:
        return Status(False, "mismatch", problem)
    if _sha256(install.library) == build.sha256:
        return Status(True, "portable", _portable(pinned))
    if not os.access(install.library.parent, os.W_OK):
        return Status(False, "read_only", _read_only(install))
    return Status(
        False,
        "pending",
        "Enzo puts its portable pgvector build in place when it starts (a small download, once "
        "per version)",
    )


def ensure(
    data: Path, http: httpx2.Client, *, install: Install | None = None, pinned: Pins | None = None
) -> Status:
    """Enzo's portable build in place before the bundled server starts (see the module's doc)."""
    install = install if install is not None else bundled()
    pinned = pinned if pinned is not None else pins()
    if pinned is None:
        # A developer's copy: their files stay as they are, and pgvector stays off.
        return Status(False, "source", NOT_RELEASE)
    build, problem = _build_for(install, pinned)
    if build is None:
        return _without(install, "mismatch", problem, keep=None)
    if _sha256(install.library) != build.sha256:
        folder = private_dir(private_dir(data) / "pgvector")
        with _locked(folder / ".lock"):
            if _sha256(install.library) != build.sha256:  # not done meanwhile by another Enzo
                failed = _put_in_place(folder, install, build, http)
                if failed is not None:
                    return failed
    return Status(True, "portable", _portable(pinned))


def _put_in_place(
    folder: Path, install: Install, build: Build, http: httpx2.Client
) -> Status | None:
    """None once the verified build is the bundled library; else why not, with pgvector off."""
    try:
        copy = _fetched(folder, build, http)
    except (PgvectorError, httpx2.HTTPError, OSError) as exc:
        detail = f"Enzo's portable pgvector could not be downloaded ({_reason(exc)})"
        return _without(install, "unavailable", detail, keep=build)
    try:
        swap_in(copy, install.library, build.sha256)
    except PgvectorError as exc:  # the copy changed after it was checked
        return _without(install, "unavailable", str(exc), keep=build)
    except OSError:
        return _without(install, "read_only", _read_only(install), keep=build)
    return None


def swap_in(source: Path, target: Path, sha256: str) -> None:
    """Replace ``target`` with ``source`` in one step, only if the copy is exactly the pinned
    bytes: a new file next to it, checked, then renamed over it. A server starting meanwhile
    sees the old library or the new one, never part of one."""
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".vector-")
    try:
        with os.fdopen(fd, "wb") as out, source.open("rb") as src:
            for block in iter(lambda: src.read(1 << 20), b""):
                out.write(block)
            out.flush()
            os.fsync(out.fileno())
        if _sha256(Path(tmp)) != sha256:
            msg = "The copy of Enzo's pgvector does not match this release, so it was not used."
            raise PgvectorError(msg)
        # Readable by Postgres, which runs as its own user when Enzo is started as root.
        Path(tmp).chmod(0o755)
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


NOT_RELEASE = (
    "this copy of Enzo was not installed from a release, so it has no checked pgvector build "
    "for the bundled database (set ENZO_DATABASE_URL to use your own Postgres)"
)


def _portable(pinned: Pins) -> str:
    return f"pgvector {pinned.version}, Enzo's portable build (runs on any processor)"


def _read_only(install: Install) -> str:
    return (
        f"Enzo cannot put its portable pgvector in place: {install.library.parent} is "
        "read-only. Install Enzo as your own user (the install command) to search by meaning"
    )


def _reason(exc: Exception) -> str:
    if isinstance(exc, PgvectorError):
        return str(exc)
    if isinstance(exc, httpx2.HTTPError):
        return f"no connection: {type(exc).__name__}"
    return str(exc)


def _build_for(install: Install, pinned: Pins) -> tuple[Build | None, str]:
    """The pinned build for this computer, if it fits the bundled Postgres exactly."""
    if install.pgserver != pinned.pgserver or install.pgvector != pinned.version:
        return None, (
            f"the bundled database (pixeltable-pgserver {install.pgserver}, pgvector "
            f"{install.pgvector}) is not the one this release of Enzo was built with "
            f"({pinned.pgserver}, {pinned.version}): run `enzo update`"
        )
    try:
        target = tui.current_platform()
    except tui.TuiError as exc:
        return None, str(exc)
    build = pinned.builds.get(target)
    if build is None:
        return None, f"this release has no pgvector build for {target}"
    return build, ""


def _without(install: Install, state: State, detail: str, *, keep: Build | None) -> Status:
    """pgvector off for this start. The wheel's own library goes, so that nothing (a database
    that already has the extension, autovacuum reading its vectors) can load it: Postgres then
    reports an error instead of dying."""
    library = install.library
    if keep is None or _sha256(library) != keep.sha256:
        with contextlib.suppress(OSError):  # read-only: the setting alone keeps it unused
            library.unlink(missing_ok=True)
    return Status(False, state, detail)


def _fetched(folder: Path, build: Build, http: httpx2.Client) -> Path:
    """The verified build in Enzo's data folder, downloaded the first time."""
    copy = folder / build.name
    if _sha256(copy) == build.sha256:
        return copy
    # ENZO_RELEASE_BASE: a mirror (or a local rehearsal). Safe: the pinned hash must still match.
    base = os.environ.get("ENZO_RELEASE_BASE") or f"https://github.com/{tui.REPO}/releases/download"
    url = f"{base.rstrip('/')}/v{__version__}/{build.name}"
    digest, size = hashlib.sha256(), 0
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".download-")
    try:
        with os.fdopen(fd, "wb") as out, http.stream("GET", url, follow_redirects=True) as reply:
            if reply.status_code != httpx2.codes.OK:
                msg = f"{reply.status_code} from the release"
                raise PgvectorError(msg)
            for chunk in reply.iter_bytes():
                size += len(chunk)
                if size > build.size:
                    msg = "the download is larger than this release's build"
                    raise PgvectorError(msg)
                digest.update(chunk)
                out.write(chunk)
        if digest.hexdigest() != build.sha256:
            msg = "the download does not match this release, so it was not used"
            raise PgvectorError(msg)
        os.replace(tmp, copy)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return copy


@contextlib.contextmanager
def _locked(path: Path) -> Iterator[None]:
    """One Enzo process at a time changes the bundled library (the gateway, `enzo eval`, …)."""
    with path.open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _sha256(file: Path) -> str | None:
    """The file's SHA-256, or None when there is no such file."""
    digest = hashlib.sha256()
    try:
        with file.open("rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                digest.update(block)
    except FileNotFoundError:
        return None
    return digest.hexdigest()
