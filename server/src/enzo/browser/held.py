"""Sign-in details typed on a one-time card (Hark gap 2): held in memory until the step uses them.

When no saved login fits, ``browser_ask_sign_in`` asks the user on its approval card. The app
sends the username and password to the gateway, not into the chat. They wait here, in memory
only, for at most ``HOLD_S`` seconds: the approved step takes them once, fills the page and
drops them. Nothing is written, logged, saved to the vault or shown to the brain.
"""

import threading
import time
from collections.abc import Callable, Mapping
from typing import Any

#: The step that asks for a one-time sign-in.
ASK_TOOL = "browser_ask_sign_in"
#: How long typed details wait for the step: the turn resumes right after the card is answered.
HOLD_S = 120.0


class HeldSignIns:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._held: dict[tuple[str, str, str], tuple[str, str, float]] = {}

    def hold(self, key: tuple[str, str, str], username: str, password: str) -> None:
        """``key``: the chat, the site and the pinned password field the card was for."""
        with self._lock:
            self._drop_old()
            self._held[key] = (username, password, self._clock() + HOLD_S)

    def take(self, key: tuple[str, str, str]) -> tuple[str, str] | None:
        """The details, once: a second take, or one after ``HOLD_S``, gets None."""
        with self._lock:
            self._drop_old()
            found = self._held.pop(key, None)
        return None if found is None else (found[0], found[1])

    def __len__(self) -> int:
        with self._lock:
            self._drop_old()
            return len(self._held)

    def _drop_old(self) -> None:
        now = self._clock()
        for key in [k for k, (_u, _p, until) in self._held.items() if until <= now]:
            del self._held[key]


def held_key(conversation: str, arguments: Mapping[str, Any]) -> tuple[str, str, str] | None:
    """Where a card's details wait: its chat, its site and its pinned password field."""
    site, seen = arguments.get("site"), arguments.get("seen")
    if not isinstance(site, str) or not isinstance(seen, str) or not site or not seen:
        return None
    return (conversation, site, seen)


def login_card(tool: str, arguments: Mapping[str, Any]) -> dict[str, str | None] | None:
    """What a one-time sign-in card shows besides its words: the site and a username hint."""
    if tool != ASK_TOOL:
        return None
    site, hint = arguments.get("site"), arguments.get("username_hint")
    return {
        "site": site if isinstance(site, str) else None,
        "username_hint": hint if isinstance(hint, str) and hint else None,
    }
