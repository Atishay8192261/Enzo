"""The user's today, and dates that cannot be when something happened (spec §6.5)."""

from datetime import UTC, date, datetime

from enzo.context import timezone_var
from enzo.schedule.recurrence import local_zone, zone


def user_today(now: datetime | None = None) -> date:
    """Today in the user's zone (from their app, else this computer's)."""
    tz = timezone_var.get()
    return (now or datetime.now(UTC)).astimezone(zone(tz) if tz else local_zone()).date()


def not_yet(day: date | None) -> str | None:
    """Why ``day`` cannot be when something happened (spec §6.5), or None when it can.

    A date after the user's today has not happened: what it dates is a plan, not a result.
    """
    today = user_today()
    if day is None or day <= today:
        return None
    return (
        f"Not saved: {day.isoformat()} is after today ({today.isoformat()}), so it has not "
        "happened yet. Something planned is not something done: say it as a plan, without the "
        "date it happened, or set a reminder for it."
    )
