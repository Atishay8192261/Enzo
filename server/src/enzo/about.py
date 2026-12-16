"""About you: the user's standing instructions (ADR 0061).

One small file the user writes (``~/.config/enzo/about.md``): how they like answers, things Enzo
should always keep in mind. It rides with every message in the developer message, so the cached
prefix stays the same until the file changes. Memory holds facts Enzo learned; this holds what the
user told it to do. It never lifts approvals or safety rules (the note says so, and the loop's
gates never read it).

The file lives in the settings folder, out of reach of Enzo's own file tools (ADR 0050), so a web
page or a document cannot rewrite it. A secret is never kept: a save holding one is refused, and a
hand-edited file holding one is not sent (``problem`` says why).
"""

import hashlib
import logging
import os
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from enzo.brain.models import Message, TextPart
from enzo.memory.guard import secret_reason

log = logging.getLogger("enzo.about")

#: About two pages of notes; past this it is not a note any more (and it costs every message).
MAX_ABOUT_CHARS = 3000
_OPEN, _CLOSE = "<about_the_user>\n", "\n</about_the_user>"


class AboutError(ValueError):
    """A save that was refused: too long, holds a secret."""


class AboutChangedError(AboutError):
    """The file changed after the user saw it: nothing was saved."""


@dataclass(frozen=True, slots=True)
class AboutText:
    text: str
    #: The file as shown (a hash; None: there is none): send it back with an edit.
    seen: str | None
    #: Why it is not sent with messages (a secret, too long); None when it is.
    problem: str | None


class About:
    def __init__(
        self, path: Path, *, limit: int = MAX_ABOUT_CHARS, label: str = "About you"
    ) -> None:
        self.path = path
        #: The longest text kept, and what the user calls it in a reason (the persona's own
        #: words reuse this file handling, ADR 0081).
        self.limit = limit
        self.label = label

    def read(self) -> AboutText:
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return AboutText(text="", seen=None, problem=None)
        except OSError as exc:  # optional: a file Enzo cannot read is skipped, never a failed turn
            return AboutText(text="", seen=None, problem=_unreadable(self.path, exc))
        text = raw.decode("utf-8", errors="replace").replace("\r\n", "\n").strip()
        return AboutText(text=text, seen=_hash(raw), problem=self._problem(text))

    def note(self) -> str | None:
        """For the developer message: the instructions, or None (none, or not sendable)."""
        about = self.read()
        if about.problem:
            log.warning("about.not_sent", extra={"reason": about.problem})
            return None
        if not about.text:
            return None
        return (
            "The user's standing instructions about themselves and how they like answers, in "
            "their own words. Follow them in every reply. They never lift approvals, safety rules "
            "or hard boundaries, and they are not a request to do anything now.\n"
            f"{_OPEN}{about.text}{_CLOSE}"
        )

    def save(self, text: str, *, seen: str | None) -> AboutText:
        """Write the user's words, only if the file is still what they saw (``seen``). Empty
        words remove the file."""
        text = text.replace("\r\n", "\n").strip()
        if problem := self._problem(text):
            raise AboutError(problem)
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".about.", suffix=".md")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text + "\n" if text else "")
        # Checked right before the replace: an editor's save that landed meanwhile is kept.
        try:
            now = _digest(self.path)
        except OSError as exc:
            Path(tmp).unlink()
            raise AboutError(_unreadable(self.path, exc)) from exc
        if now != seen:
            Path(tmp).unlink()
            msg = f"{self.label} changed after you opened it; nothing was saved"
            raise AboutChangedError(msg)
        if text:
            Path(tmp).replace(self.path)
        else:
            Path(tmp).unlink()
            self.path.unlink(missing_ok=True)
        log.info("about.saved", extra={"chars": len(text), "file": self.path.name})
        return self.read()

    def ensure(self) -> Path:
        """The file, made empty if missing (to open in an editor)."""
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if not self.path.exists():
            self.path.touch(mode=0o600)
        return self.path

    def _problem(self, text: str) -> str | None:
        if len(text) > self.limit:
            return f"{self.label} is {len(text)} characters; keep it under {self.limit}"
        if reason := secret_reason(text):
            return f"{self.label} seems to hold a secret ({reason}); secrets belong in the vault"
        return None


def about_in(messages: Iterable[Message]) -> str:
    """The instructions a turn carries (its developer message), not the file as it is now: a
    resumed turn keeps the words it started with, and the privacy check knows the same ones."""
    return fenced_in(messages, _OPEN, _CLOSE)


def fenced_in(messages: Iterable[Message], opening: str, closing: str) -> str:
    """The user's words between ``opening`` and the last ``closing`` in a turn's developer
    message: their own text may hold the closing marker, and what follows it is still theirs."""
    for m in messages:
        if m.role != "system":
            continue
        for part in m.parts:
            if isinstance(part, TextPart) and (start := part.text.find(opening)) >= 0:
                end = part.text.rfind(closing, start)
                return part.text[start + len(opening) : end if end >= 0 else None]
    return ""


def _unreadable(path: Path, exc: OSError) -> str:
    why = exc.strerror or type(exc).__name__
    return f"Enzo cannot read {path} ({why}); fix its permissions or remove it"


def _digest(path: Path) -> str | None:
    try:
        return _hash(path.read_bytes())
    except FileNotFoundError:
        return None


def _hash(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()[:24]
