"""``Enzo.app``: the small app that starts Enzo in the background on a Mac (ADR 0134).

macOS gives Screen Recording and Accessibility to the app a program was started from. Under launchd
that would be a bare "python3.13", which an update replaces, or which macOS does not even list. So
launchd starts this app and the app starts Enzo: the switches say "Enzo", and stay. They are tied to
the app's exact bytes, so it is built once (``clients/mac``), kept in the package, and put in place
only where it is missing or damaged. It takes no argument and no environment (``enzo.c``)."""

import logging
import os
import shutil
import tarfile
import tempfile
from pathlib import Path

log = logging.getLogger("enzo.deploy")

NAME = "Enzo.app"
BUNDLE_ID = "dev.atie.enzo"
BUILT = Path(__file__).with_name("enzo-app.tar.gz")
#: Fixed in the app too: it reads no setting.
FOLDER = Path(".local") / "share" / "enzo"
#: The link to the environment Enzo is installed in; its Python is what the app starts.
PROGRAM = "program"


def program(home: Path) -> Path:
    return home / FOLDER / NAME / "Contents" / "MacOS" / "Enzo"


def ready(exe: Path, home: Path) -> Path | None:
    """The program launchd starts, in place for the Enzo of ``exe``. None: it can't be, and Enzo
    then stays on without it; only jobs on the Mac's screen miss their switches."""
    installed = exe.resolve().parent.parent
    if not (installed / "pyvenv.cfg").exists():
        return None  # not an environment of its own: nothing the app could start
    folder = home / FOLDER
    try:
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        _link(folder / PROGRAM, installed)
        if not _whole(folder / NAME):
            _unpack(folder)
    except (OSError, tarfile.TarError) as exc:
        log.warning("mac_app.not_in_place", extra={"error": str(exc)[:500]})
        return None
    return program(home)


def remove(home: Path) -> None:
    folder = home / FOLDER
    (folder / PROGRAM).unlink(missing_ok=True)
    shutil.rmtree(folder / NAME, ignore_errors=True)


def _link(link: Path, to: Path) -> None:
    if link.is_symlink() and link.readlink() == to:
        return
    new = link.with_name(f".{PROGRAM}-{os.getpid()}")
    new.unlink(missing_ok=True)
    new.symlink_to(to)
    new.replace(link)


def _whole(app: Path) -> bool:
    """Whether every file of the built app is there, unchanged."""
    with tarfile.open(BUILT) as built:
        for item in built.getmembers():
            here = app.parent / item.name
            packed = built.extractfile(item)
            if packed is None:
                continue
            if not here.is_file() or here.is_symlink() or here.read_bytes() != packed.read():
                return False
    return os.access(app / "Contents" / "MacOS" / "Enzo", os.X_OK)


def _unpack(folder: Path) -> None:
    with tempfile.TemporaryDirectory(prefix=".enzo-app-", dir=folder) as made:
        with tarfile.open(BUILT) as built:
            built.extractall(made, filter="data")
        shutil.rmtree(folder / NAME, ignore_errors=True)
        (Path(made) / NAME).replace(folder / NAME)
