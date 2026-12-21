"""``home.json`` is changed by Home's routes in threads: two changes at once both stay."""

import json
import threading
import time
from pathlib import Path

import pytest

from enzo.home import connect, state, weather


def test_changes_made_at_once_all_stay(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A slow read lets every thread read the record before any writes it back: without one
    # change at a time, each would write what it read and drop the others' changes.
    real = state.load

    def slow(config_dir: Path) -> dict[str, object]:
        found = real(config_dir)
        time.sleep(0.02)
        return found

    monkeypatch.setattr(state, "load", slow)
    jobs = [
        lambda: state.dismiss(tmp_path, "card-a"),
        lambda: state.set_hidden(tmp_path, "news", hide=True),
        lambda: state.save_layout(tmp_path, ["weather", "news"], ["weather"]),
        lambda: connect.record(tmp_path, "google", "read your mail"),
        lambda: weather.keep_place(tmp_path, 37.33, -121.89, "fahrenheit"),
    ]
    threads = [threading.Thread(target=job) for job in jobs]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    record = json.loads((tmp_path / state.HOME_FILE).read_text(encoding="utf-8"))
    assert record["dismissed"] == ["card-a"]
    assert record["hidden"] == ["news"]
    assert record["layout"] == {"order": ["weather", "news"], "wide": ["weather"]}
    assert record["connect"]["google"]["reason"] == "read your mail"
    assert record["weather"]["unit"] == "fahrenheit"
    assert [p.name for p in tmp_path.iterdir()] == [state.HOME_FILE]  # no temp file left


def test_a_write_that_fails_leaves_the_record_and_no_temp_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state.dismiss(tmp_path, "card-a")

    def broken(_obj: object) -> str:
        raise OSError("disk full")

    monkeypatch.setattr("enzo.home.state.json.dumps", broken)
    with pytest.raises(OSError, match="disk full"):
        state.save(tmp_path, {"dismissed": ["other"]})
    monkeypatch.undo()
    assert state.read_choices(tmp_path) == (["card-a"], [])
    assert [p.name for p in tmp_path.iterdir()] == [state.HOME_FILE]


def test_nothing_is_written_when_nothing_changed(tmp_path: Path) -> None:
    connect.record(tmp_path, "google", "read your mail")
    path = tmp_path / state.HOME_FILE
    before = path.stat().st_mtime_ns
    time.sleep(0.01)
    connect.record(tmp_path, "google", "read your mail")  # the same miss, just now: no write
    weather.forget_place(tmp_path)  # no place kept: no write
    assert path.stat().st_mtime_ns == before
