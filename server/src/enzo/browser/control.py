"""The user takes control of Enzo's browser for one step, then hands it back (ADR 0111).

While the user has control, Enzo's browser steps are refused, the user sees the page as the
preview sees it (secret fields blacked out, approved sites only), and their clicks and keys go to
the page one at a time. Nothing they see or type is kept: the brain is told only when they had
control. Control ends when they hand back, after ``IDLE_S`` with no input, or ``MAX_S`` in all.
"""

import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

#: Control ends after this long with no click or key from the user.
IDLE_S = 300.0
#: Control ends after this long in all, input or not.
MAX_S = 1200.0
#: The shortest time between two frames of the same chat while the user has control.
FRAME_GAP_S = 0.2
#: The keys the user may press on their own: no shortcuts (save, print, view source, new window).
KEYS = frozenset(
    {
        "Enter",
        "Tab",
        "Shift+Tab",
        "Backspace",
        "Delete",
        "Escape",
        "ArrowUp",
        "ArrowDown",
        "ArrowLeft",
        "ArrowRight",
        "Home",
        "End",
        "PageUp",
        "PageDown",
        "Space",
    }
)
#: The step that asks the user to take control, on a card (ADR 0111, question 4).
ASK_TOOL = "browser_ask_control"


class ControlError(Exception):
    """A control request that cannot be done now: the reason is said to the user as is."""


class TooSoonError(ControlError):
    """A frame asked for sooner than ``FRAME_GAP_S`` after the last."""


@dataclass
class Control:
    """One stretch of the user's control. ``id`` is the secret the app sends with each input."""

    started: float
    started_at: datetime
    last_input: float
    id: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    last_frame: float = float("-inf")

    def ends_at(self) -> float:
        return min(self.last_input + IDLE_S, self.started + MAX_S)

    def expired(self, now: float) -> bool:
        return now >= self.ends_at()


class Clock:
    """Monotonic seconds for timeouts and wall time for what the brain is told."""

    def __init__(
        self,
        now: Callable[[], float] = time.monotonic,
        wall: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.now = now
        self.wall = wall


def span_words(started: datetime, ended: datetime, why: str) -> str:
    """What the brain is told, and nothing else: when the user had control and how it ended."""
    return (
        f"The user had control of the browser from {started:%H:%M} to {ended:%H:%M} UTC "
        f"({why}). Look at the page again before the next step: it may have changed."
    )


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")
    control: str = Field(min_length=1, max_length=64)


class Click(_Input):
    kind: Literal["click"]
    x: float = Field(ge=0, le=10000)
    y: float = Field(ge=0, le=10000)
    count: Literal[1, 2] = 1


class TypeText(_Input):
    kind: Literal["type"]
    text: str = Field(min_length=1, max_length=500)


class Key(_Input):
    kind: Literal["key"]
    key: str = Field(max_length=20)


class Scroll(_Input):
    kind: Literal["scroll"]
    x: float = Field(ge=0, le=10000)
    y: float = Field(ge=0, le=10000)
    dx: float = Field(ge=-3000, le=3000)
    dy: float = Field(ge=-3000, le=3000)


class Back(_Input):
    kind: Literal["back"]


Input = Annotated[Click | TypeText | Key | Scroll | Back, Field(discriminator="kind")]
