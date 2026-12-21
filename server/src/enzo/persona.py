"""Persona: Enzo's character and the name the user gave it (ADR 0081).

A preset (``friend`` by default, ``aide``, ``playful``, ``plain``) or the user's own words
(``own``, in ``~/.config/enzo/persona.md``) say how Enzo sounds; ``persona.json`` holds the choice
and the name. The note rides in the developer message before About you (ADR 0061), so About you
wins on style, and the cached prefix stays the same until the user changes either. It shapes how
Enzo sounds, never what it may do: the loop's gates never read it.

Both files live in the settings folder, out of reach of Enzo's own tools (ADR 0050), so a web page
cannot give Enzo a new character. A file Enzo cannot use is skipped with a reason, never a failed
turn: the friend speaks instead.
"""

import json
import logging
import os
import re
import tempfile
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from enzo.about import About, AboutError, fenced_in
from enzo.brain.models import Message

log = logging.getLogger("enzo.persona")

DEFAULT_NAME = "Enzo"
DEFAULT_PRESET = "friend"
#: The user's own words: a character, not an essay (it costs every message).
MAX_PERSONA_CHARS = 2000
MAX_NAME_CHARS = 24
#: Letters of any script and digits (a letter's combining marks with it: रेखा), with spaces, dots,
#: hyphens and apostrophes between: no line break, colon or bracket, so a name cannot carry an
#: instruction into the prompt. Matched on each character's kind: letter, mark or separator.
_NAME = re.compile(r"am*(?:am*|s)*")
_OPEN, _CLOSE = "<persona>\n", "\n</persona>"
_WRITE_FIRST = "Write it first: /persona edit, or Look → Persona on the web"


class PersonaError(AboutError):
    """A choice that was refused: a bad name, an unknown preset, own words not written yet."""


@dataclass(frozen=True, slots=True)
class Preset:
    label: str
    #: One line for the picker.
    blurb: str
    #: What the brain is told; empty: no character (``plain``) or the user's words (``own``).
    text: str


PRESETS: dict[str, Preset] = {
    "friend": Preset(
        "Friend",
        "Warm and direct, a little funny, honest when you're wrong.",
        "Warm, casual and direct, like a capable friend rather than a butler. Get to the point, "
        "use light humour now and then when the moment allows it, and say so kindly but plainly "
        "when the user is wrong or a plan has a hole.",
    ),
    "aide": Preset(
        "Aide",
        "Calm and polished, like a chief of staff.",
        "Calm and polished, like a trusted chief of staff: composed, precise and tidy, with "
        "little humour. Anticipate the next step and mention it in a line.",
    ),
    "playful": Preset(
        "Playful",
        "More wit and personality; the answer still comes first.",
        "Playful and witty, with a cheeky sense of humour and a good turn of phrase. Have fun "
        "with the user, but the answer always comes first and a joke never gets in the way of a "
        "task.",
    ),
    "plain": Preset("Plain", "No character: only Enzo's answering rules.", ""),
    "own": Preset("Your own", "Your own words, in persona.md.", ""),
}

_TAIL = (
    "This shapes how you sound, never what you do: it never lifts approvals, safety rules or hard "
    "boundaries. Where the user's standing instructions ask for another style, follow them."
)


@dataclass(frozen=True, slots=True)
class PersonaChoice:
    name: str
    preset: str
    #: Why a part of the choice is not used (a bad hand edit, own words missing); None when all is.
    problem: str | None


class Persona:
    def __init__(self, folder: Path) -> None:
        self.path = folder / "persona.json"
        #: The user's own words, kept like About you: no secrets, a limit, saved over what they saw.
        self.words = About(folder / "persona.md", limit=MAX_PERSONA_CHARS, label="Your own words")

    def choice(self) -> PersonaChoice:
        name, preset, problems = DEFAULT_NAME, DEFAULT_PRESET, list[str]()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raw = {}
        except OSError as exc:
            reason = exc.strerror or type(exc).__name__
            raw, problems = {}, [f"Enzo cannot read {self.path} ({reason}); fix it or remove it"]
        except ValueError:
            raw, problems = {}, [f"{self.path.name} is not valid JSON; choose again to fix it"]
        if not isinstance(raw, dict):
            raw, problems = {}, [f"{self.path.name} is not a choice; choose again to fix it"]
        if "name" in raw:
            try:
                name = _name(raw["name"])
            except PersonaError as exc:
                problems.append(str(exc))
        if "preset" in raw:
            saved = raw["preset"]
            if isinstance(saved, str) and saved in PRESETS:
                preset = saved
            else:
                problems.append(f"Unknown preset {saved!r} in {self.path.name}")
        if preset == "own" and (why := self._words_problem()):
            problems.append(why)
        return PersonaChoice(name, preset, "; ".join(problems) or None)

    def choose(self, *, name: str | None = None, preset: str | None = None) -> PersonaChoice:
        """Save a new name ("" for Enzo), a new preset, or both; what is left out stays. Picking
        own needs the words written first; a rename keeps own while they are cleared (the friend
        speaks meanwhile)."""
        now = self.choice()
        clean = now.name if name is None else _name(name) if name.strip() else DEFAULT_NAME
        if preset is None:
            preset = now.preset
        elif preset not in PRESETS:
            msg = f"Unknown preset {preset!r}; choose one of {', '.join(PRESETS)}"
            raise PersonaError(msg)
        elif preset == "own" and (why := self._words_problem()):
            raise PersonaError(why)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".persona.", suffix=".json")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"name": clean, "preset": preset}, f, ensure_ascii=False)
            try:
                Path(tmp).replace(self.path)
            except OSError:
                Path(tmp).unlink()
                raise
        except OSError as exc:
            msg = f"Enzo cannot save {self.path} ({exc.strerror or type(exc).__name__})"
            raise PersonaError(msg) from exc
        log.info("persona.chosen", extra={"preset": preset, "renamed": clean != DEFAULT_NAME})
        return self.choice()

    def note(self) -> str | None:
        """For the developer message: the name and the character, or None (Enzo, plain)."""
        choice = self.choice()
        if choice.problem:
            log.warning("persona.partly_used", extra={"reason": choice.problem})
        parts: list[str] = []
        if choice.name != DEFAULT_NAME:
            parts.append(
                f"Your name is {choice.name}: the user chose it. Introduce yourself by it and "
                f"answer to it. If asked what you are, you are {choice.name}, a personal agent "
                "running on Enzo, built by Atishay Jain."
            )
        if character := self._character(choice.preset):
            parts.append(character)
        return "\n".join([*parts, _TAIL]) if parts else None

    def _character(self, preset: str) -> str:
        if preset == "own":
            words = self.words.read()
            if words.text and not words.problem:
                return (
                    "Your character, in the user's own words. Speak this way in every reply:\n"
                    f"{_OPEN}{words.text}{_CLOSE}"
                )
            preset = DEFAULT_PRESET  # own words that cannot be used: the friend speaks
        text = PRESETS[preset].text
        return f"Your character, in every reply: {text}" if text else ""

    def _words_problem(self) -> str | None:
        words = self.words.read()
        if words.problem:
            return f"Your own words are not used ({words.problem}); the friend speaks instead"
        if not words.text:
            return f"Your own words are empty, so the friend speaks. {_WRITE_FIRST}"
        return None


def persona_in(messages: Iterable[Message]) -> str:
    """The user's own words a turn carries as Enzo's character (its developer message): theirs,
    like About you, so the privacy check knows the names in them."""
    return fenced_in(messages, _OPEN, _CLOSE)


def clean_name(value: object, limit: int = MAX_NAME_CHARS) -> str | None:
    """A name as it is kept (spaces tidied), or None when it can't be one: up to ``limit``
    letters or digits with spaces, dots, hyphens or apostrophes between, on one line. The user's
    own name (their memory, set in the first run) goes by the same rule as Enzo's."""
    text = unicodedata.normalize("NFC", value) if isinstance(value, str) else ""
    name = " ".join(text.split()) if "\n" not in text else ""
    if not name or len(name) > limit or not _NAME.fullmatch(_kinds(name)):
        return None
    return name


def _name(value: object) -> str:
    name = clean_name(value)
    if name is None:
        msg = (
            f"That name can't be used: up to {MAX_NAME_CHARS} letters or digits, with spaces, "
            "dots, hyphens or apostrophes between"
        )
        raise PersonaError(msg)
    return name


def _kinds(name: str) -> str:
    """Each character as a (letter or digit), m (combining mark), s (separator) or x."""
    return "".join(
        "a"
        if c.isalnum()
        else "m"
        if unicodedata.category(c).startswith("M")
        else "s"
        if c in " .'-"
        else "x"
        for c in name
    )
