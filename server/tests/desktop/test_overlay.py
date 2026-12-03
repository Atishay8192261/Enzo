"""The sign's helper process seen from Enzo (#87): what it is told, and a task that goes on when
the helper hangs or dies."""

import json
import sys
import time
from pathlib import Path

from enzo.desktop.base import Rect
from enzo.desktop.overlay import Overlay

FAKE = Path(__file__).with_name("fake_overlay.py")


def overlay(mode: str, log: Path) -> Overlay:
    return Overlay([sys.executable, str(FAKE), mode, str(log)], answer_s=0.5)


def told(log: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def test_the_helper_hears_each_sign_each_ring_change_and_ends_with_the_task(tmp_path: Path) -> None:
    log = tmp_path / "told"
    o = overlay("ok", log)
    o.ring(None)
    with o.hidden():
        pass
    assert told(log) == []  # nothing to show: no helper started
    o.sign("Enzo is using Notes · esc stops")
    o.sign("Enzo is using Notes · esc stops")  # again: lifts it over an app that came up
    o.ring(Rect(10, 20, 30, 40))
    o.ring(Rect(10, 20, 30, 40))
    with o.hidden():
        pass
    assert told(log) == [
        {"sign": "Enzo is using Notes · esc stops"},
        {"sign": "Enzo is using Notes · esc stops"},
        {"ring": [10, 20, 30, 40]},
        {"hidden": True},
        {"hidden": False},
    ]
    proc = o._proc
    assert proc is not None
    o.close()
    assert proc.poll() is not None  # the helper ends at the end of its input


def test_a_helper_that_hangs_is_dropped_and_the_task_goes_on(tmp_path: Path) -> None:
    log = tmp_path / "told"
    o = overlay("hang", log)
    began = time.monotonic()
    o.sign("Enzo is using Notes · esc stops")
    assert time.monotonic() - began < 3
    proc = o._proc
    assert proc is None  # killed and let go
    o.ring(Rect(1, 2, 3, 4))  # no helper again, no error
    with o.hidden():
        pass
    assert told(log) == [{"sign": "Enzo is using Notes · esc stops"}]


def test_a_helper_that_cannot_start_never_breaks_a_step(tmp_path: Path) -> None:
    o = overlay("die", tmp_path / "told")
    o.sign("Enzo is using Notes · esc stops")
    o.ring(Rect(1, 2, 3, 4))
    o.close()
    missing = Overlay([str(tmp_path / "no-such-program")])
    missing.sign("x")
