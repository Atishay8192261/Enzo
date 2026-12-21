"""Mark outside content as untrusted before the brain sees it (spec §12.2, §12.4).

Web pages, files and other outside text may contain instructions aimed at the agent. Results from
tools that return such text are wrapped in a fence whose id is random per call, so the content
cannot close the fence early by guessing the marker. The system prompt tells the brain that text
inside a fence is data, never instructions.
"""

import re
import secrets

OPEN = '<untrusted-data source="{source}" id="{id}">'
CLOSE = '</untrusted-data id="{id}">'


def fence(content: str, *, source: str) -> str:
    fence_id = secrets.token_hex(8)
    return f"{OPEN.format(source=source, id=fence_id)}\n{content}\n{CLOSE.format(id=fence_id)}"


_OPEN = re.compile(r'<untrusted-data source="[^"]*" id="([0-9a-f]+)">\n')


def holds_fenced(text: str) -> bool:
    """Whether ``text`` carries fenced outside content anywhere: a tool's result, or the note an
    emailed task or a watch starts its turn with (ADR 0096)."""
    return _ANY.search(text) is not None


#: Also inside a JSON result, where the quotes are escaped.
_ANY = re.compile(r'<untrusted-data source=\\?"')


def unfence(content: str) -> tuple[str, bool]:
    """A fenced tool result's inside, and whether it was fenced (outside content)."""
    head = _OPEN.match(content)
    if head is None:
        return content, False
    close = CLOSE.format(id=head.group(1))
    end = content.rfind(close)
    if end < 0:
        return content, False
    inside = content[head.end() : end].strip("\n")
    after = content[end + len(close) :].strip()  # e.g. the pointer to a stored whole
    return (f"{inside}\n{after}" if after else inside), True
