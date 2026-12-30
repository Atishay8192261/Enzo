"""Enzo stays on, on the user's own computer (ADR 0134).

From the first `enzo` or `enzo web` it runs as the service of ADR 0034, so reminders come after a
restart and closing a window stops nothing. The apps only connect to it. Turned off, or where it
cannot run, Enzo works as before: it starts with an app and stops after the last one closes.
"""

import json
import logging
import os
import pwd
from collections.abc import Callable, Mapping
from pathlib import Path

from enzo import __version__, launcher, updates
from enzo.config import Settings
from enzo.deploy import record, service
from enzo.paths import private_dir, state_dir

log = logging.getLogger("enzo.cli")

CHOICE = "stay-on.json"
TOLD = (
    "Enzo stays on in the background and starts with this computer, so reminders and jobs keep "
    "going. To turn that off: enzo service remove"
)
#: Set for a start of the user's own, this Enzo runs their way: only its port is carried over.
_OWN_WAY = "ENZO_"
_FINE = frozenset({"ENZO_PORT"})


def ensure(
    *,
    mgr: service.Manager | None = None,
    say: Callable[[str], None] = print,
    environ: Mapping[str, str] = os.environ,
) -> bool:
    """Before an app opens: turn it on where it is not yet. True once it is on."""
    if service.recorded_port() is not None:
        return True
    try:
        mgr = mgr or service.manager()
    except service.ServiceError:
        return False
    if not _wanted(environ) or mgr.problem() is not None:
        return False
    state, port = state_dir(), Settings().port
    private_dir(state / "clients")
    with launcher.locked(state):
        if service.recorded_port() is None:  # else another app turned it on meanwhile
            if not launcher.hand_over(state, port):
                return False  # an app is open, or a job runs: the next start turns it on
            say("Starting Enzo. The first start takes about a minute…")
            problem = _turn_on(mgr, port, environ)
            chosen(on=problem is None, failed=problem)
        return service.recorded_port() is not None


def _turn_on(mgr: service.Manager, port: int, environ: Mapping[str, str]) -> str | None:
    """Why it did not work, or None. Never in the user's way: undone, Enzo works as before."""
    try:
        problem = service.install(
            service.this_enzo(), port, mgr=mgr, terminal=environ, boot=False
        ).problem
    except (service.ServiceError, OSError) as exc:
        problem = str(exc)
    if problem is not None:
        log.warning("stay_on.failed", extra={"error": problem[:500]})
        service.remove(mgr=mgr)
    return problem


def turn_off(*, mgr: service.Manager | None = None) -> None:
    """Off for good, after an update too. The Enzo that runs goes on until the last app closes."""
    chosen(on=False)
    service.forget(mgr=mgr)


def is_on() -> bool | None:
    """Whether the user's Enzo stays on. None: not a choice here (a clone, or another machine's)."""
    if service.here():
        return True
    saved = _choice().get("on")
    if service.recorded_port() is not None or (saved is None and updates.upgrade_argv() is None):
        return None
    return saved is not False  # the next app that opens turns it on


def chosen(*, on: bool, failed: str | None = None) -> None:
    """Remember whether the user's Enzo stays on, or that it could not (tried again by the next
    version)."""
    _save({"on": on, "version": __version__, **({"failed": failed[:500]} if failed else {})})


def tell(say: Callable[[str], None] = print) -> None:
    """Once, as the first app closes or the browser opens: that Enzo stays on."""
    saved = _choice()
    if saved.get("on") and not saved.get("told"):
        say(TOLD)
        _save({**saved, "told": True})


def _wanted(environ: Mapping[str, str]) -> bool:
    saved = _choice()
    if saved.get("on") is False and not (
        saved.get("failed") and saved.get("version") != __version__
    ):
        return False
    return (
        updates.upgrade_argv() is not None  # installed for a user, not a clone or a test
        # Folders moved by the terminal alone: a login doesn't know them, so it would find no data.
        and not any(environ.get(k) for k in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME"))
        and not any(k.startswith(_OWN_WAY) and k not in _FINE for k in environ)
        and _home_is_the_users()
        and record.load(Settings().config_dir) is None  # theirs is on another machine
    )


def _home_is_the_users() -> bool:
    """False with a HOME of another folder (a test copy beside the user's Enzo): a service starts
    with the user's own, so it would open the other Enzo's data."""
    return Path.home().resolve() == Path(pwd.getpwuid(os.getuid()).pw_dir).resolve()


def _choice() -> dict[str, object]:
    try:
        saved = json.loads((state_dir() / CHOICE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return saved if isinstance(saved, dict) else {}


def _save(choice: Mapping[str, object]) -> None:
    path = private_dir(state_dir()) / CHOICE
    path.write_text(json.dumps(choice) + "\n", encoding="utf-8")
