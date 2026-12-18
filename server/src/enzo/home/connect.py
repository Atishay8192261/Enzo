"""Connection cards (ADR 0102 #2): what could not be done because a service was not connected.

Recorded from the places that already know, never from a model: a finished turn whose tool
refused with "/login google" (or GitHub) or whose model account was missing, and a watch or the
brief that read through ``Sources.call`` and found no connected tool. One record per service in
``home.json`` with the latest reason in the user's words; the card comes from it once the service
is still not connected and was not dismissed in the last 30 days.
"""

import re
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from enzo.agent.loop import TurnOutcome
from enzo.home.state import editing, load, moment

#: service: (its name for the user, the settings section that connects it)
SERVICES = {
    "google": ("Google", "accounts"),  # both sign in under Settings → Accounts
    "github": ("GitHub", "accounts"),
    "model": ("a model account", "accounts"),
}
#: A card dismissed stays gone this long.
DISMISSED_FOR = timedelta(days=30)
#: The latest reason is kept fresh this often (a watch checks every few minutes).
REFRESH_AFTER = timedelta(hours=1)
#: The sign-in a tool error asks for: ``/login google read``, ``run /login github``.
_HINT = re.compile(r"/login (google|github)\b")
#: What Enzo would have done, by the connector a call went through (service label or tool name).
_READS = {
    "Gmail": ("google", "read your email"),
    "Google Calendar": ("google", "see your calendar"),
    "GitHub": ("github", "check your pull requests"),
}
_BY_TOOL = (
    ("gmail", "read your email"),
    ("calendar", "see your calendar"),
    ("drive", "use your Drive files"),
    ("github", "work with your GitHub"),
)


def record(config_dir: Path, service: str, reason: str, now: datetime | None = None) -> None:
    """Note that ``reason`` (what Enzo would have done) was not possible for ``service``."""
    now = now or datetime.now(UTC)
    with editing(config_dir) as found:
        events = found.get("connect")
        events = events if isinstance(events, dict) else {}
        old = events.get(service)
        old = old if isinstance(old, dict) else {}
        seen = moment(old.get("at"))
        if old.get("reason") == reason and seen is not None and now - seen < REFRESH_AFTER:
            return  # no write on every check
        events[service] = {**old, "reason": reason, "at": now.isoformat()}
        found["connect"] = events


def missing_read(config_dir: Path, label: str) -> None:
    """A read through a connector (``Sources.call``) found it not connected."""
    if label in _READS:
        service, reason = _READS[label]
        record(config_dir, service, reason)


def pending(config_dir: Path, now: datetime | None = None) -> list[tuple[str, str]]:
    """``(service, reason)`` for each service with a recent miss that was not dismissed lately.
    The caller drops the ones that are connected now."""
    now = now or datetime.now(UTC)
    events = load(config_dir).get("connect")
    out: list[tuple[str, str]] = []
    for service in SERVICES:
        e = events.get(service) if isinstance(events, dict) else None
        if not isinstance(e, dict) or not isinstance(e.get("reason"), str):
            continue
        said = moment(e.get("dismissed_at"))
        at = moment(e.get("at"))
        if said is not None and (now - said < DISMISSED_FOR or at is None or at <= said):
            continue
        out.append((service, e["reason"]))
    return out


def dismiss(config_dir: Path, service: str, now: datetime | None = None) -> None:
    with editing(config_dir) as found:
        events = found.get("connect")
        events = events if isinstance(events, dict) else {}
        old = events.get(service)
        kept = old if isinstance(old, dict) else {}
        events[service] = {**kept, "dismissed_at": (now or datetime.now(UTC)).isoformat()}
        found["connect"] = events


class ConnectNotes:
    """Hears each finished turn: a tool that refused with a sign-in hint, or a model account
    that was missing, is a connection card (``ConversationService.add_finished``)."""

    def __init__(self, config_dir: Path) -> None:
        self._config_dir = config_dir

    def __call__(
        self, _chat: uuid.UUID, _text: str, _origin: str | None, outcome: TurnOutcome
    ) -> None:
        if outcome.failure == "not_connected":
            record(self._config_dir, "model", "answer you")
        for done in outcome.tool_outcomes:
            found = _HINT.search(done.result.content) if done.status != "ok" else None
            if found is not None:
                name = done.call.name
                reason = next((r for p, r in _BY_TOOL if p in name), "do what you asked")
                record(self._config_dir, found.group(1), reason)


def words(service: str, reason: str) -> str:
    """ "Connect Google so Enzo can read your email.\""""
    return f"Connect {SERVICES[service][0]} so Enzo can {reason}."
