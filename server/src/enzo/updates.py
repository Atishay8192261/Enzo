"""New releases of Enzo: notice one, and install it from the apps or with `enzo update`.

The check asks PyPI (where `enzo update` installs from) for the newest enzo-agent, at most every
12 hours and only while an app asks, so a closed Enzo never calls out. ``ENZO_UPDATE_CHECK=off``
turns it off. Installing is what the install script does: every file of the release (Enzo's own
wheel and each dependency) is downloaded and checked against the SHA-256 the release pins, then
`uv tool install` installs from exactly those files. A copy installed any other way (a clone, an
always-on machine) says how to update instead.
"""

import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import httpx2
from packaging.version import InvalidVersion, Version

from enzo import __version__, rosetta
from enzo.paths import private_dir

log = logging.getLogger("enzo.updates")

INDEX = "https://pypi.org/pypi/enzo-agent/json"
#: The newest release's own install.sh (it pins its version and tested dependencies), not main's.
INSTALL = (
    "curl -fsSL https://github.com/Atishay8192261/Enzo/releases/latest/download/install.sh | sh"
)
RELEASES = "https://github.com/Atishay8192261/Enzo/releases"
#: Each release's dependency versions and the SHA-256 of every package (what install.sh uses).
FILES = ("enzo-constraints.txt", "enzo-requirements.txt")
#: Every file checked against its pinned SHA-256, and wheels only: no package's code runs.
_HASHED = ("--require-hashes", "--no-build", "-r")
#: In the settings folder, next to feed.json. No secret: when PyPI was asked and what it said.
UPDATE_FILE = "update.json"
EVERY_S = 12 * 3600


@dataclass(frozen=True, slots=True)
class Latest:
    version: str | None
    checked_at: float


def checking() -> bool:
    return os.environ.get("ENZO_UPDATE_CHECK", "on").lower() not in ("off", "0", "false", "no")


def newer(latest: str | None, current: str = __version__) -> bool:
    """A release newer than this one (a pre-release never counts)."""
    if latest is None:
        return False
    try:
        found = Version(latest)
        return not found.is_prerelease and found > Version(current)
    except InvalidVersion:
        return False


def upgrade_argv() -> list[str] | None:
    """The command that installs the newest release, or None for a copy not installed by the
    install script (a `uv tool` environment, which `uv tool upgrade` updates)."""
    uv = shutil.which("uv")
    if uv is None or "uv" not in sys.prefix.split(os.sep):
        return None
    if rosetta.under_rosetta():
        # An install from before #84 runs on an Intel Python: install again on a native one.
        return [uv, "tool", "install", "--upgrade", "--python", rosetta.ARM64_PYTHON, "enzo-agent"]
    return [uv, "tool", "upgrade", "enzo-agent"]


async def latest(folder: Path, http: httpx2.AsyncClient, *, now: float | None = None) -> Latest:
    """The newest release, from the last answer when it is under 12 hours old."""
    now = time.time() if now is None else now
    file = folder / UPDATE_FILE
    try:
        saved = json.loads(file.read_text(encoding="utf-8"))
        if now - float(saved["checked_at"]) < EVERY_S:
            return Latest(saved.get("latest"), float(saved["checked_at"]))
    except (OSError, ValueError, KeyError, TypeError):
        pass
    found: str | None = None
    try:
        reply = await http.get(os.environ.get("ENZO_UPDATE_URL", INDEX), timeout=5.0)
        reply.raise_for_status()
        found = str(reply.json()["info"]["version"])
    except (httpx2.HTTPError, ValueError, KeyError, TypeError) as exc:
        # Offline or PyPI down: say nothing now and ask again next time.
        log.info("update.check_failed", extra={"error": type(exc).__name__})
        return Latest(None, now)
    private_dir(folder)
    file.write_text(json.dumps({"checked_at": now, "latest": found}), encoding="utf-8")
    log.info("update.checked", extra={"latest": found, "current": __version__})
    return Latest(found, now)


@dataclass(frozen=True, slots=True)
class Upgraded:
    ok: bool
    #: The version on disk now (None when it could not be read).
    version: str | None
    #: What uv said, for the log and for a failure shown to the user (its last lines).
    output: str


def upgrade(version: str, *, move_to_arm64: bool = False) -> Upgraded:
    """Install exactly ``version`` (the release the user saw) over this one, even when a newer
    one came out since; ``enzo update`` asks again later. Like install.sh: every file is first
    downloaded into a throwaway environment and checked against the release's SHA-256 (no
    package built, so none of their code runs), and `uv tool install` then installs only those
    files (--offline): it checks no hashes itself. ``move_to_arm64`` moves a Rosetta install to
    a native Python (#84). The running process keeps its own code: the gateway restarts itself
    after this."""
    argv = upgrade_argv()
    if argv is None or (rosetta.under_rosetta() and not move_to_arm64):
        return Upgraded(ok=False, version=None, output=f"Run the install command again: {INSTALL}")
    uv = argv[0]
    python = rosetta.ARM64_PYTHON if move_to_arm64 else sys.executable
    with tempfile.TemporaryDirectory(prefix="enzo-update-") as work:
        folder = Path(work)
        try:
            constraints, requirements = _release_files(version, folder)
        except (httpx2.HTTPError, OSError) as exc:
            log.info("update.files_failed", extra={"error": type(exc).__name__})
            return Upgraded(
                ok=False,
                version=installed_version(),
                output=f"The SHA-256 of Enzo {version}'s packages could not be downloaded, so "
                "nothing was changed. Try again later.",
            )
        check = str(folder / "check")
        install = ["tool", "install", "--upgrade", "--offline", "--no-build"]
        if move_to_arm64:
            install += ["--python", python]
        steps = [
            [uv, "venv", "-q", "--python", python, check],
            [uv, "pip", "install", "-q", "--python", check, *_HASHED, str(requirements)],
            [uv, *install, "--constraints", str(constraints), f"enzo-agent=={version}"],
        ]
        said: list[str] = []
        for step in steps:
            done = subprocess.run(step, capture_output=True, text=True, check=False)  # noqa: S603 - uv
            said.append((done.stdout + done.stderr).strip())
            if done.returncode != 0:
                log.info("update.ran", extra={"code": done.returncode, "step": step[1]})
                if step[1] == "pip":
                    said.append(
                        "A download failed or did not match the SHA-256 this release pins, so "
                        "nothing was changed."
                    )
                return Upgraded(
                    ok=False, version=installed_version(), output="\n".join(filter(None, said))
                )
    log.info("update.ran", extra={"code": 0})
    return Upgraded(ok=True, version=installed_version(), output="\n".join(filter(None, said)))


def _release_files(version: str, folder: Path) -> tuple[Path, Path]:
    """The release's constraints and hash files, from its GitHub release (where install.sh
    gets them), saved in ``folder``."""
    saved = []
    with httpx2.Client(follow_redirects=True, timeout=30.0) as http:
        for name in FILES:
            reply = http.get(f"{RELEASES}/download/v{version}/{name}")
            reply.raise_for_status()
            (folder / name).write_bytes(reply.content)
            saved.append(folder / name)
    return saved[0], saved[1]


def newest_release(http: httpx2.Client) -> str | None:
    """The newest release on PyPI, asked now (for `enzo update`), or None when PyPI can't say."""
    try:
        reply = http.get(os.environ.get("ENZO_UPDATE_URL", INDEX), timeout=10.0)
        reply.raise_for_status()
        return str(reply.json()["info"]["version"])
    except (httpx2.HTTPError, ValueError, KeyError, TypeError):
        return None


def installed_version() -> str | None:
    """The version on disk now (this process still runs the one it started with)."""
    found = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            "import importlib.metadata as m; print(m.version('enzo-agent'))",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    version = found.stdout.strip()
    return version if found.returncode == 0 and version else None
