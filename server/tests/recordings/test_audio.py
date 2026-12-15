"""A recording is cut into pieces OpenAI takes, at quiet places, losing nothing (ADR 0078)."""

import io
import time
import wave
from pathlib import Path

import pytest

from enzo.recordings.audio import (
    PIECE_SECONDS,
    RATE,
    RecordingError,
    length,
    minutes,
    pieces,
)
from enzo.voice import MAX_BYTES
from tests.recordings.sounds import m4a, pitch, samples, wav


def frames(data: bytes) -> int:
    with wave.open(io.BytesIO(data)) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, RATE)
        return int(w.getnframes())


def test_the_longest_piece_is_under_openais_limit() -> None:
    assert PIECE_SECONDS * RATE * 2 + 44 < MAX_BYTES  # 16-bit mono WAV, header included


def test_pieces_end_in_the_silences_and_keep_every_sample(tmp_path: Path) -> None:
    got = list(pieces(wav(tmp_path / "call.wav"), most=10, search=3))
    assert [pitch(data) for _, data in got] == [300, 600, 900]
    sizes = [frames(data) for _, data in got]
    assert sum(sizes) == len(samples(((0, 29.0),)))  # nothing lost, nothing twice
    assert all(size <= 10 * RATE for size in sizes)
    starts = [start for start, _ in got]
    assert starts[0] == 0
    assert 9.0 <= starts[1] <= 10.0  # inside the first silence
    assert 19.0 <= starts[2] <= 20.0  # inside the second
    assert starts[1:] == [starts[0] + sizes[0] / RATE, (sizes[0] + sizes[1]) / RATE]


def test_with_no_quiet_place_a_piece_still_stops_in_time(tmp_path: Path) -> None:
    got = list(pieces(wav(tmp_path / "hum.wav", ((440, 25.0),)), most=10, search=3))
    sizes = [frames(data) for _, data in got]
    assert all(7 * RATE <= size <= 10 * RATE for size in sizes[:-1])  # within the search
    assert sizes[-1] <= 10 * RATE
    assert sum(sizes) == 25 * RATE


def test_an_hour_long_recording_is_cut_in_seconds(tmp_path: Path) -> None:
    """Each piece is joined once, never the whole held sound again for every frame: that took
    minutes for a 21-minute meeting in the live check (ADR 0078)."""
    hour = wav(tmp_path / "hour.wav", ((0, 3600.0),))
    began = time.perf_counter()
    sizes = [frames(data) for _, data in pieces(hour)]
    assert time.perf_counter() - began < 15
    assert len(sizes) == 7  # quiet everywhere: each piece ends at the start of its search
    assert sum(sizes) == 3600 * RATE


def test_a_phone_recording_is_read_whatever_its_format(tmp_path: Path) -> None:
    memo = m4a(tmp_path / "memo.m4a")
    assert length(memo) == pytest.approx(29, abs=0.2)
    got = list(pieces(memo, most=10, search=3))
    assert [pitch(data) for _, data in got] == [300, 600, 900]
    assert sum(frames(data) for _, data in got) == pytest.approx(29 * RATE, abs=RATE // 10)


def test_a_file_that_is_not_a_recording_is_refused_in_words(tmp_path: Path) -> None:
    fake = tmp_path / "notes.mp3"
    fake.write_text("these are words, not sound")
    with pytest.raises(RecordingError, match="not a recording"):
        length(fake)


def test_minutes_round_up() -> None:
    assert [minutes(s) for s in (0, 1, 60, 61, 3599)] == [1, 1, 1, 2, 60]
