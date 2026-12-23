"""A recording read with PyAV (FFmpeg inside the wheel, nothing to install) and cut into pieces
OpenAI takes one at a time (ADR 0078).

Checked 2026-12-15 (developers.openai.com/api/docs/guides/speech-to-text.md): "The
Transcriptions API accepts files up to 25 MB. For larger recordings ... split the file into
chunks of 25 MB or less. Avoid splitting in the middle of a sentence."

Each piece is 16 kHz mono 16-bit WAV (32 000 bytes a second): ten minutes is 19.2 MB, under the
limit whatever the recording's own format. A piece ends at the quietest half second of the last
30 seconds before ten minutes, so a cut falls between words when there is a pause to find.
"""

import io
import math
import wave
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

from enzo.later import later

if TYPE_CHECKING:
    import av
    import numpy as np
    import numpy.typing as npt
else:
    av, np = later("av"), later("numpy")

#: Samples a second in each piece: speech needs no more.
RATE = 16_000
#: The longest piece, in seconds.
PIECE_SECONDS = 600
#: How far back from the longest piece a quiet place to cut is looked for, in seconds.
SEARCH_SECONDS = 30
#: The window whose loudness is compared, in seconds.
WINDOW_SECONDS = 0.5

type Samples = npt.NDArray[np.int16]


class RecordingError(Exception):
    """The file is not a recording Enzo can read, in plain words."""


def length(path: Path) -> float:
    """How long the recording is, in seconds: from the file's own header when it says, else by
    reading it through."""
    try:
        with av.open(str(path)) as container:
            stream = _audio(container, path)
            if stream.duration is not None and stream.time_base is not None:
                return float(stream.duration * stream.time_base)
            if container.duration is not None:
                return container.duration / av.time_base
    except av.FFmpegError as exc:
        raise RecordingError(f"{path.name} is not a recording Enzo can read") from exc
    return sum(len(s) for s in _decoded(path)) / RATE


def pieces(
    path: Path,
    *,
    most: float | None = None,
    search: float | None = None,
) -> Iterator[tuple[float, bytes]]:
    """The recording as WAV pieces of at most ``most`` seconds (``PIECE_SECONDS``), in order,
    each with the second it starts at. Every sample is in exactly one piece."""
    most = PIECE_SECONDS if most is None else most
    search = SEARCH_SECONDS if search is None else search
    limit, step = int(most * RATE), int(WINDOW_SECONDS * RATE)
    # Frames are joined once a piece's worth has arrived, never on every frame (that is
    # quadratic: minutes for a 21-minute meeting).
    held: list[Samples] = []
    count = start = 0
    for samples in _decoded(path):
        held.append(samples)
        count += len(samples)
        if count <= limit:
            continue
        joined = np.concatenate(held)
        while len(joined) > limit:
            cut = _quiet_cut(joined[:limit], int(search * RATE), step)
            yield start / RATE, _wav(joined[:cut])
            start += cut
            joined = joined[cut:]
        held, count = [joined], len(joined)
    if count:
        yield start / RATE, _wav(np.concatenate(held))


def _quiet_cut(samples: Samples, search: int, step: int) -> int:
    """Where to end a piece: the middle of the quietest window in the last ``search`` samples."""
    end = len(samples)
    first = max(end - search, step)
    count = (end - first) // step
    if count < 1:
        return end
    region = samples[end - count * step : end].astype(np.float64).reshape(count, step)
    loudness = np.sqrt((region**2).mean(axis=1))
    quietest = int(np.argmin(loudness))
    return end - count * step + quietest * step + step // 2


def _decoded(path: Path) -> Iterator[Samples]:
    """The recording's sound, as 16 kHz mono 16-bit samples, a frame at a time."""
    resampler = av.AudioResampler(format="s16", layout="mono", rate=RATE)
    try:
        with av.open(str(path)) as container:
            stream = _audio(container, path)
            for frame in container.decode(stream):
                for out in resampler.resample(frame):
                    yield out.to_ndarray().reshape(-1).astype(np.int16, copy=False)
            for out in resampler.resample(None):
                yield out.to_ndarray().reshape(-1).astype(np.int16, copy=False)
    except av.FFmpegError as exc:
        raise RecordingError(f"{path.name} could not be read to the end ({exc})") from exc


def _audio(container: "av.container.InputContainer", path: Path) -> "av.AudioStream":
    if not container.streams.audio:
        raise RecordingError(f"{path.name} has no sound in it")
    return container.streams.audio[0]


def _wav(samples: Samples) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(samples.astype("<i2").tobytes())
    return out.getvalue()


def minutes(seconds: float) -> int:
    """Whole minutes, rounded up: a 30-second clip is "1 min"."""
    return max(1, math.ceil(seconds / 60))
