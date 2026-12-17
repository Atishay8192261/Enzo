"""``home.json``: what the user chose about Home, in Enzo's settings folder next to ``feed.json``.

It holds the cards the user dismissed, the built-in panels they hid and, per service, the latest
time something could not be done because it was not connected (ADR 0102 #2). No secret.
"""

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from enzo.paths import private_dir

HOME_FILE = "home.json"
MAX_DISMISSED = 500


def load(config_dir: Path) -> dict[str, Any]:
    """The whole record; empty when there is none or it cannot be read."""
    try:
        raw = json.loads((config_dir / HOME_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def save(config_dir: Path, record: dict[str, Any]) -> None:
    path = private_dir(config_dir) / HOME_FILE
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(record) + "\n", encoding="utf-8")
    temp.replace(path)


def read_choices(config_dir: Path) -> tuple[list[str], list[str]]:
    """The card keys the user dismissed, and the built-in panels they hid."""
    record = load(config_dir)
    try:
        dismissed, hidden = record["dismissed"], record["hidden"]
    except KeyError:
        return [], []
    if not all(isinstance(x, str) for x in (*dismissed, *hidden)):
        return [], []
    return dismissed, hidden


def _write_choices(config_dir: Path, dismissed: list[str], hidden: list[str]) -> None:
    record = load(config_dir)
    record["dismissed"], record["hidden"] = dismissed[-MAX_DISMISSED:], hidden
    save(config_dir, record)


def dismiss(config_dir: Path, key: str) -> None:
    dismissed, hidden = read_choices(config_dir)
    if key not in dismissed:
        _write_choices(config_dir, [*dismissed, key], hidden)


def set_hidden(config_dir: Path, key: str, *, hide: bool) -> None:
    dismissed, hidden = read_choices(config_dir)
    wanted = [k for k in hidden if k != key] + ([key] if hide else [])
    _write_choices(config_dir, dismissed, wanted)


def moment(value: object) -> datetime | None:
    try:
        return datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None
