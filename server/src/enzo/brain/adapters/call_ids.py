"""The ids of tool calls in a chat another model wrote, as OpenAI and Claude take them."""

import hashlib
import re

#: Claude's rule for characters, OpenAI's for length. Kimi's "functions.look:0" breaks both APIs.
_FITS = re.compile(r"[a-zA-Z0-9_-]{1,64}")


class CallIds:
    """One request's ids, in the order of the chat: the same chat always gets the same ones, so a
    saved prompt stays valid. Each is used once; some local servers count from 0 in every reply."""

    def __init__(self) -> None:
        self._used: set[str] = set()
        self._reply: dict[str, str] = {}

    def reply(self) -> None:
        """A new reply starts: results that follow answer its calls."""
        self._reply = {}

    def own(self, call_id: str) -> None:
        """A call sent back exactly as this company made it."""
        self._used.add(call_id)

    def call(self, call_id: str) -> str:
        wire = call_id
        while wire in self._used or not _FITS.fullmatch(wire):
            wire = f"call_{hashlib.sha256(f'{wire} {len(self._used)}'.encode()).hexdigest()[:24]}"
        self._used.add(wire)
        self._reply[call_id] = wire
        return wire

    def result(self, call_id: str) -> str:
        return self._reply.get(call_id, call_id)
