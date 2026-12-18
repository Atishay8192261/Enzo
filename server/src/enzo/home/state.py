"""``home.json``: what the user chose about Home, in Enzo's settings folder next to ``feed.json``.

It holds the cards the user dismissed, the built-in panels they hid, how they arranged the panels
(order, and which are wide) and, per service, the latest time something could not be done because
it was not connected (ADR 0102 #2). No secret.
"""

import contextlib
import json
import os
import tempfile
import threading
from collections.abc import Callable, Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

from enzo.paths import private_dir

HOME_FILE = "home.json"
MAX_DISMISSED = 500
#: More panels than anyone keeps on Home: a longer layout is cut, never refused.
MAX_LAYOUT = 200


def load(config_dir: Path) -> dict[str, Any]:
    """The whole record; empty when there is none or it cannot be read."""
    try:
        raw = json.loads((config_dir / HOME_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


#: One change to ``home.json`` at a time in this process: Home's routes run in threads, and two
#: at once (a drag and a hide, two tabs) would each write what they read, losing one change.
_lock = threading.RLock()


def save(config_dir: Path, record: dict[str, Any]) -> None:
    """Write the whole record: to a temp file of its own, then moved over, so a reader never
    sees half of it and two writers never share a temp file."""
    folder = private_dir(config_dir)
    with _lock:
        fd, temp = tempfile.mkstemp(dir=folder, prefix=f".{HOME_FILE}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as out:
                out.write(json.dumps(record) + "\n")
            Path(temp).replace(folder / HOME_FILE)
        except BaseException:
            Path(temp).unlink(missing_ok=True)
            raise


@contextlib.contextmanager
def editing(config_dir: Path) -> Iterator[dict[str, Any]]:
    """The record, to change in place: written back when the block ends (only if it changed),
    with no other change in between."""
    with _lock:
        record = load(config_dir)
        before = json.dumps(record, sort_keys=True)
        yield record
        if json.dumps(record, sort_keys=True) != before:
            save(config_dir, record)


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
    with editing(config_dir) as record:
        record["dismissed"], record["hidden"] = dismissed[-MAX_DISMISSED:], hidden


def dismiss(config_dir: Path, key: str) -> None:
    with _lock:
        dismissed, hidden = read_choices(config_dir)
        if key not in dismissed:
            _write_choices(config_dir, [*dismissed, key], hidden)


def set_hidden(config_dir: Path, key: str, *, hide: bool) -> None:
    with _lock:
        dismissed, hidden = read_choices(config_dir)
        wanted = [k for k in hidden if k != key] + ([key] if hide else [])
        _write_choices(config_dir, dismissed, wanted)


def read_layout(config_dir: Path) -> tuple[list[str], set[str]]:
    """How the user arranged Home's panels: their keys in order, and those shown wide. Empty
    when they never moved one (Home keeps its own order) or the record cannot be read."""
    layout = load(config_dir).get("layout")
    if not isinstance(layout, dict):
        return [], set()
    order, wide = layout.get("order"), layout.get("wide")
    if not isinstance(order, list) or not isinstance(wide, list):
        return [], set()
    keys = [k for k in order if isinstance(k, str)]
    return list(dict.fromkeys(keys))[:MAX_LAYOUT], {k for k in wide if isinstance(k, str)}


def save_layout(config_dir: Path, order: list[str], wide: list[str]) -> None:
    order = list(dict.fromkeys(order))[:MAX_LAYOUT]
    with editing(config_dir) as record:
        record["layout"] = {"order": order, "wide": [k for k in dict.fromkeys(wide) if k in order]}


def arranged[T](items: list[T], key: Callable[[T], str], order: list[str]) -> list[T]:
    """``items`` in the user's order: the ones they placed first, as placed, then any new ones
    in the order they came (a new panel joins at the end)."""
    place = {k: i for i, k in enumerate(order)}
    known = sorted((x for x in items if key(x) in place), key=lambda x: place[key(x)])
    return known + [x for x in items if key(x) not in place]


def moment(value: object) -> datetime | None:
    try:
        return datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None
