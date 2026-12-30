"""Provider-neutral errors. Adapters map every provider failure onto exactly one of these."""

from typing import ClassVar


class BrainError(Exception):
    """Base error. Carries provider and model so each failure is logged per spec §1.3.4."""

    kind: ClassVar[str] = "error"
    #: Only these failures may trigger the single fallback attempt (spec §1.3.4).
    fallback_eligible: ClassVar[bool] = False
    #: The same call may well work a moment later (ADR 0139).
    passing: ClassVar[bool] = False

    #: How long the provider asked Enzo to wait before the next try.
    wait_s: float = 0.0

    def __init__(self, message: str, *, provider: str, model: str) -> None:
        super().__init__(message)
        self.provider = provider
        self.model = model
        #: The router's records of every attempt behind this error (``CallRecord``s), so a
        #: failure is never lost on the way to the ledger (spec §1.3.4 step 1).
        self.attempts: tuple[object, ...] = ()


class RateLimitError(BrainError):
    kind = "rate_limit"
    fallback_eligible = True
    passing = True


class UsedUpError(RateLimitError):
    """The plan's limit is reached or the credit is gone: asking again only hammers it."""

    passing = False


class ProviderServerError(BrainError):
    kind = "server_error"
    fallback_eligible = True
    passing = True


class ProviderConnectionError(BrainError):
    """The provider could not be reached at all. Treated like a server error for fallback."""

    kind = "connection"
    fallback_eligible = True
    passing = True


class ProviderTimeoutError(BrainError):
    kind = "timeout"
    fallback_eligible = True
    passing = True


class AuthError(BrainError):
    kind = "auth"


class KeyAdviceError(AuthError):
    """A refused key whose message Enzo wrote itself (never the provider's words, never the key):
    safe to show, and it says what to do (ADR 0080)."""


class BadRequestError(BrainError):
    kind = "bad_request"


class UnsupportedCapabilityError(BrainError):
    """The brain does not offer this capability. Never emulate it silently (spec §1.3.2)."""

    kind = "unsupported"


#: The kinds of a call that no model answered: it says nothing about what was asked.
NO_ANSWER = frozenset(
    e.kind
    for e in (RateLimitError, ProviderServerError, ProviderConnectionError, ProviderTimeoutError)
)
