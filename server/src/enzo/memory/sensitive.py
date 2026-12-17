"""Keep sensitive topics out of memory (ADR 0089): a switch the user turns on.

Enzo remembers health, beliefs, politics, sexuality and money owed as it does any other fact
until the user turns the switch on. Then a memory the brain says is about one of them is refused
before anything is written, and the brain says why, as it does for a secret.

The brain names the topic when it saves a memory (an optional field of ``remember`` and of each
fact in ``note_person``): there is no second model run and no list of words. The topic is never
stored. What the user types themselves (Memory.md, an import they picked from) is not checked:
they chose it.
"""

import json
import logging
from pathlib import Path
from typing import Literal

from enzo.paths import private_dir

log = logging.getLogger("enzo.memory.sensitive")

type Topic = Literal["health", "beliefs", "politics", "sexuality", "debts"]

#: Each topic in the words the user reads.
TOPICS: dict[Topic, str] = {
    "health": "health",
    "beliefs": "religion or beliefs",
    "politics": "politics",
    "sexuality": "sexuality",
    "debts": "money owed",
}
#: In Enzo's settings folder, next to brief.json. Holds no secret.
FILE = "memory.json"
#: What the brain is told the field is for.
FIELD_HELP = (
    "Only when the memory is about the user's health, religion or beliefs, politics, "
    "sexuality, or money owed (by or to them): which one. Leave it out for anything else. "
    "Be honest: the user may have asked Enzo not to keep those."
)


class KeepOut:
    """The user's choice, kept in ``memory.json``: off until they turn it on."""

    def __init__(self, folder: Path) -> None:
        self._path = folder / FILE

    def on(self) -> bool:
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return False
        except (OSError, ValueError):  # a broken file: off, as if never turned on
            log.warning("memory.sensitive.unreadable")
            return False
        return isinstance(raw, dict) and raw.get("keep_sensitive_out") is True

    def set(self, on: bool) -> None:
        path = private_dir(self._path.parent) / FILE
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps({"keep_sensitive_out": on}) + "\n", encoding="utf-8")
        temp.replace(path)
        log.info("memory.sensitive.set", extra={"on": on})

    def refusal(self, topic: Topic | None) -> str | None:
        """Why a memory about ``topic`` must not be kept, or None when it may be."""
        if topic is None or not self.on():
            return None
        return (
            f"Not saved: it is about {TOPICS[topic]}, and the user asked Enzo to keep "
            "sensitive topics out of its memory."
        )

    def words(self) -> str:
        if not self.on():
            return (
                "Enzo remembers sensitive topics like any other: "
                "/memory sensitive on keeps them out."
            )
        return (
            "Enzo keeps sensitive topics out of memory: health, religion or beliefs, politics, "
            "sexuality and money owed are not remembered. "
            "/memory sensitive off lets it remember them."
        )
