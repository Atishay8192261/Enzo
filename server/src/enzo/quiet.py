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
from datetime import UTC, datetime, time, timedelta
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
        window = self.read().window
        return window is not None and window.holds(await self._local_time(at))

    def gate(self) -> Notify:
        """``notify``, held during quiet hours. For everything but reminders."""

        async def notify(title: str, body: str) -> bool:
            if await self.quiet_now():
                state = self.read()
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
        state = self.read()
        if state.held == 0 or await self.quiet_now(now):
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
        local = self._clock().astimezone(where)
        end = datetime.combine(local.date(), state.window.end, tzinfo=where)
        if end <= local:
            end += timedelta(days=1)
        return end.astimezone(UTC)

    def busy(self) -> bool:
        return False

    async def _local_time(self, at: datetime | None = None) -> time:
        now = self._clock() if at is None else at
        return now.astimezone(zone(await self._user_zone())).time()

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
