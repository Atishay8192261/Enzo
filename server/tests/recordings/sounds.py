"""Test recordings: tones with silences between them, so a test can tell which part of the
recording a piece holds (its pitch) and where a quiet place to cut is (the silences)."""

import wave
from collections.abc import Sequence
from pathlib import Path

import av
import numpy as np

from enzo.recordings.audio import RATE

#: (pitch in Hz, or 0 for silence; seconds)
type Part = tuple[int, float]

#: Three tones of 9 seconds with a second of silence between them: 29 seconds.
THREE: Sequence[Part] = ((300, 9.0), (0, 1.0), (600, 9.0), (0, 1.0), (900, 9.0))


def samples(parts: Sequence[Part], rate: int = RATE) -> np.ndarray:
    out = []
    for pitch, seconds in parts:
        t = np.arange(int(seconds * rate)) / rate
        out.append(0.5 * np.sin(2 * np.pi * pitch * t) if pitch else np.zeros(len(t)))
    return (np.concatenate(out) * 32767).astype(np.int16)


def wav(path: Path, parts: Sequence[Part] = THREE, rate: int = RATE) -> Path:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(samples(parts, rate).tobytes())
    return path


def m4a(path: Path, parts: Sequence[Part] = THREE) -> Path:
    """The same sound as AAC in an MP4 container, at 44.1 kHz stereo, as a phone records it."""
    rate = 44_100
    mono = samples(parts, rate).astype(np.float32) / 32767
    with av.open(str(path), "w", format="mp4") as out:
        stream = out.add_stream("aac", rate=rate, layout="stereo")
        size = 1024
        for at in range(0, len(mono), size):
            block = mono[at : at + size]
            frame = av.AudioFrame.from_ndarray(
                np.vstack([block, block]).astype(np.float32), format="fltp", layout="stereo"
            )
            frame.sample_rate = rate
            frame.pts = at
            for packet in stream.encode(frame):
                out.mux(packet)
        for packet in stream.encode(None):
            out.mux(packet)
    return path


def pitch(wav_bytes: bytes) -> int:
    """The loudest pitch in a WAV piece, to the nearest 100 Hz."""
    import io  # noqa: PLC0415 - only this helper reads WAV bytes

    with wave.open(io.BytesIO(wav_bytes)) as w:
        rate = w.getframerate()
        data = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float64)
    spectrum = np.abs(np.fft.rfft(data))
    loudest = float(np.fft.rfftfreq(len(data), 1 / rate)[int(np.argmax(spectrum))])
    return round(loudest / 100) * 100
