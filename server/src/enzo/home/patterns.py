"""A repeated ask that keeps its rhythm (ADR 0102 #1), found from when the user asked.

The coach (ADR 0050) records a repeated ask as an idea; the times come from the same record of
what the user typed, read when Home is drawn, so nothing more is stored. No model call.
"""

from collections import Counter
from collections.abc import Sequence
from datetime import datetime
from zoneinfo import ZoneInfo

#: Days with an ask needed for a rhythm (three asks in one evening are one day), and how close
#: (minutes) the times of day must be.
MIN_ASKS = 3
SPREAD_MIN = 60
_DAY = 24 * 60


def routine(asked: Sequence[datetime], tz: ZoneInfo) -> dict[str, str] | None:
    """``{"weekday": "Monday"}`` when asks on three or more days fell on one weekday; else
    ``{"time": "09:00"}`` when asks on three or more days were within an hour of the same time."""
    local = [a.astimezone(tz) for a in asked]
    days = Counter(d.weekday() for d in {a.date() for a in local})
    if days and (top := max(days.values())) >= MIN_ASKS:
        first = min(d for d, n in days.items() if n == top)  # a tie: the earlier day
        return {"weekday": next(a for a in local if a.weekday() == first).strftime("%A")}
    minutes = sorted((a.hour * 60 + a.minute, a.date()) for a in local)
    best: int | None = None
    most = 0
    for centre, _ in minutes:
        near = len(
            {d for m, d in minutes if min((m - centre) % _DAY, (centre - m) % _DAY) <= SPREAD_MIN}
        )
        if near > most:
            best, most = centre, near
    if best is None or most < MIN_ASKS:
        return None
    return {"time": f"{best // 60:02d}:{best % 60:02d}"}


def schedule_text(ask: str, found: dict[str, str] | None) -> str | None:
    """The words the app types into the chat to set it up: "Every Monday at 09:00: <ask>"."""
    if found is None:
        return None
    if "weekday" in found:
        return f"Every {found['weekday']} at 09:00: {ask}"
    return f"Every day at {found['time']}: {ask}"
