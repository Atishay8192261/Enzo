"""The user's one answer to "may a company's AI do what your local AI can't?" (ADR 0140).

Asked once, on a card, the first time it matters; it holds for every chat, and Settings changes it.
In ``local-ai.json`` in Enzo's settings folder, next to ``quiet.json``. It holds no secret.
"""

import json
import logging
from pathlib import Path

from enzo.paths import private_dir

log = logging.getLogger("enzo.brain.companies")

COMPANIES_FILE = "local-ai.json"


class Companies:
    def __init__(self, folder: Path | None = None) -> None:
        self._path = folder / COMPANIES_FILE if folder is not None else None
        self._said: bool | None = None

    def read(self) -> bool | None:
        """None: not asked yet. A broken file is no yes, so it is asked again."""
        if self._path is None:
            return self._said
        try:
            said = json.loads(self._path.read_text(encoding="utf-8"))["companies"]
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError):
            log.warning("companies.unreadable")
            return None
        return said if isinstance(said, bool) else None

    def save(self, *, allowed: bool) -> None:
        self._said = allowed
        if self._path is None:
            return
        path = private_dir(self._path.parent) / COMPANIES_FILE
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps({"companies": allowed}) + "\n", encoding="utf-8")
        temp.replace(path)
