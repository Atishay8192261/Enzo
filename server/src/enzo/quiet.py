"""Quiet hours (EZ-05, ADR 0071): no desktop notification at night, one note when they end.

During the user's quiet window, reports Enzo makes on its own (task and watch reports, helpers'
and workflows' endings, the brief) still reach the chat and the Feed, but make no desktop
notification. A reminder still notifies: the user chose its time. When the window ends, one
notification says how many updates waited.

The window is in the user's own zone: the zone of their latest message, else this computer's.
Its end is found on the wall clock, checked with the reminders (timers stall while a Mac sleeps).
The setting and the count of what waited live in ``quiet.json`` next to ``feed.json``.
"""

import json
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta, tzinfo
from pathlib import Path

from enzo.paths import private_dir
from enzo.schedule.notify import Notify
from enzo.schedule.recurrence import zone

log = logging.getLogger("enzo.quiet")

#: In Enzo's settings folder, next to feed.json. Holds no secret.
QUIET_FILE = "quiet.json"

_CLOCK = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")

#: The zone of the user's latest message (None: not known).
type ZoneSource = Callable[[], Awaitable[str | None]]


class QuietError(ValueError):
    """A window that cannot be used, in words for the user."""


@dataclass(frozen=True, slots=True)
class Window:
    """From ``start`` to ``end`` on the user's clock; across midnight when ``end`` is earlier."""

    start: time
    end: time

    @classmethod
    def parse(cls, start: str, end: str) -> "Window":
        window = cls(_clock(start), _clock(end))
        if window.start == window.end:
            msg = "Quiet hours need a start and an end that differ, like 22:00-07:30."
            raise QuietError(msg)
        return window

    def holds(self, at: time) -> bool:
        if self.start < self.end:
            return self.start <= at < self.end
        return at >= self.start or at < self.end

    def words(self) -> str:
        return f"{self.start:%H:%M}-{self.end:%H:%M}"


def _clock(text: str) -> time:
    if not isinstance(text, str):
        msg = f"“{text}” is not a time of day: write it like 22:00 or 7:30."
        raise QuietError(msg)
    found = _CLOCK.match(text.strip())
    if not found:
        msg = f"“{text}” is not a time of day: write it like 22:00 or 7:30."
        raise QuietError(msg)
    return time(int(found.group(1)), int(found.group(2)))


@dataclass(frozen=True, slots=True)
class QuietState:
    window: Window | None
    #: Notifications held since the window began, told in one note when it ends.
    held: int


class QuietHours:
    """The user's quiet window, a gate for notifications, and the note when it ends.

    Also a runner worker (``Runner.add``): each tick sends the note once the window is over.
    """

    def __init__(
        self,
        folder: Path,
        notify: Notify,
        user_zone: ZoneSource,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        on_change: Callable[[], None] | None = None,
    ) -> None:
        self._path = folder / QUIET_FILE
        self._notify = notify
        self._user_zone = user_zone
        self._clock = clock
        self._on_change = on_change

    def read(self) -> QuietState:
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            return _parse_state(raw)
        except FileNotFoundError:
            return QuietState(None, 0)
        except (OSError, ValueError, KeyError, TypeError):  # a broken file: no quiet hours
            log.warning("quiet.unreadable")
            return QuietState(None, 0)

    def set(self, start: str, end: str) -> Window:
        window = Window.parse(start, end)
        self._write(QuietState(window, self.read().held))
        if self._on_change is not None:
            self._on_change()
        return window

    def off(self) -> int:
        """No quiet hours from now on. Returns how many updates were waiting (none are lost:
        they are in the Feed)."""
        held = self.read().held
        self._write(QuietState(None, 0))
        if self._on_change is not None:
            self._on_change()
        return held

    async def quiet_now(self, at: datetime | None = None) -> bool:
        where = zone(await self._user_zone())
        return self._holds(self.read(), at, where)

    def gate(self) -> Notify:
        """``notify``, held during quiet hours. For everything but reminders."""

        async def notify(title: str, body: str) -> bool:
            # The zone first: from the read to the write nothing awaits, so a change made
            # meanwhile (quiet hours turned off) is never written over.
            where = zone(await self._user_zone())
            state = self.read()
            if self._holds(state, None, where):
                self._write(QuietState(state.window, state.held + 1))
                log.info("quiet.held", extra={"held": state.held + 1})
                if self._on_change is not None:
                    self._on_change()
                return False
            return await self._notify(title, body)

        return notify

    # The runner's worker protocol.

    async def recover(self, now: datetime) -> None:
        """Nothing to settle: the count of what waited is on disk."""

    async def tick(self, now: datetime) -> None:
        where = zone(await self._user_zone())  # before the read: see gate()
        state = self.read()
        if state.held == 0 or self._holds(state, now, where):
            return
        self._write(QuietState(state.window, 0))
        noun = "update" if state.held == 1 else "updates"
        log.info("quiet.over", extra={"held": state.held})
        await self._notify("Enzo", f"While you were away: {state.held} {noun}. See the Feed.")

    async def next_due(self) -> datetime | None:
        """When the window ends, if something waits for it (the gateway stays up till then)."""
        state = self.read()
        if state.held == 0 or state.window is None:
            return None
        where = zone(await self._user_zone())
        now = self._clock()
        today = now.astimezone(where).date()
        # The next instant the user's clock reads the end, found on the UTC timeline: on the
        # night clocks go back the end happens twice (fold 0, then 1), and comparing local
        # times would ignore the fold and give an end already past.
        ends = (
            datetime.combine(day, state.window.end, tzinfo=where).replace(fold=fold).astimezone(UTC)
            for day in (today, today + timedelta(days=1))
            for fold in (0, 1)
        )
        return min(end for end in ends if end > now)

    def busy(self) -> bool:
        return False

    def _holds(self, state: QuietState, at: datetime | None, where: tzinfo) -> bool:
        now = self._clock() if at is None else at
        return state.window is not None and state.window.holds(now.astimezone(where).time())

    def _write(self, state: QuietState) -> None:
        body: dict[str, int | str] = {"held": state.held}
        if state.window is not None:
            body |= {"start": f"{state.window.start:%H:%M}", "end": f"{state.window.end:%H:%M}"}
        path = private_dir(self._path.parent) / QUIET_FILE
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(body) + "\n", encoding="utf-8")
        temp.replace(path)


def _parse_state(raw: object) -> QuietState:
    if not isinstance(raw, dict) or set(raw) - {"start", "end", "held"}:
        raise ValueError
    held = raw.get("held", 0)
    if isinstance(held, bool) or not isinstance(held, int) or held < 0:
        raise ValueError
    start = raw.get("start")
    end = raw.get("end")
    if start is None and end is None:
        if held > 0:
            raise ValueError
        return QuietState(None, 0)
    if not isinstance(start, str) or not isinstance(end, str):
        raise ValueError
    return QuietState(Window.parse(start, end), held)
