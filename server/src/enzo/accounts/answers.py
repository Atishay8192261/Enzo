"""An answer that says nothing about a sign-in: the service is down or busy, or something in between
answered in its place (a hotel's Wi-Fi page, an office proxy). It never ends a sign-in, and it is
said in plain words with the one thing to do."""

import httpx2

from enzo.brain.errors import BrainError, ProviderServerError, RateLimitError
from enzo.connectors.mcp import is_page, passes


def trouble(who: str, response: httpx2.Response, so: str = "") -> str | None:
    """What went wrong, or None for the service's own answer (a refusal has its own words).
    ``so``: what that means here, e.g. "so nothing was connected"."""
    status = response.status_code
    so = f", {so}" if so else ""
    if status == httpx2.codes.TOO_MANY_REQUESTS:
        return f"{who} is busy right now{so}. Try again in a few minutes."
    if passes(status) and status != httpx2.codes.NETWORK_AUTHENTICATION_REQUIRED:
        return f"{who} is having trouble right now (HTTP {status}){so}. Try again in a few minutes."
    if is_page(response):
        return (
            f"Enzo got a web page instead of an answer from {who}{so}. If this network has a "
            "sign-in page (Wi-Fi, work), sign in there first, then try again."
        )
    return None


def renewal_trouble(who: str, response: httpx2.Response, provider: str) -> BrainError | None:
    """The same while renewing a sign-in, which stays: the next use tries again."""
    msg = trouble(who, response, "so Enzo could not renew the sign-in")
    if msg is None:
        return None
    busy = response.status_code == httpx2.codes.TOO_MANY_REQUESTS
    return (RateLimitError if busy else ProviderServerError)(msg, provider=provider, model="")
