"""How long a provider asks Enzo to wait before the next try (ADR 0139)."""

from collections.abc import Mapping
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

from enzo.brain.errors import BrainError


def with_wait[E: BrainError](error: E, headers: Mapping[str, str]) -> E:
    """``error`` with the wait the provider's answer asks for."""
    error.wait_s = _seconds(headers)
    return error


def _seconds(headers: Mapping[str, str]) -> float:
    """From ``retry-after-ms`` (OpenAI, Anthropic) or ``retry-after`` (seconds or a date,
    RFC 9110 §10.2.3); 0 when it does not say so in a way that can be read."""
    try:
        if (ms := headers.get("retry-after-ms")) is not None:
            return max(0.0, float(ms) / 1000)
        if (after := headers.get("retry-after")) is None:
            return 0.0
        if after.strip().isdecimal():
            return float(after)
        return max(0.0, (parsedate_to_datetime(after) - datetime.now(UTC)).total_seconds())
    except (ValueError, TypeError):
        return 0.0
