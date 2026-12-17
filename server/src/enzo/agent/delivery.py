"""Files go with the reply that made them (spec §3 step 7, §10.3, §10.4; ADR 0038).

A file Enzo creates or edits during a turn is attached to that turn's reply: the apps show it
there, ready to open or download, instead of a sentence saying where to go find it. Which files
come from the transcript itself (the tools that write a file say which one, ``Tool.delivers``),
so a reopened chat shows the same files as the live reply did. A file that is gone by the end of
the turn (deleted, or moved away) is not offered.
"""

import mimetypes
from collections.abc import Callable, Sequence
from pathlib import Path

from pydantic import BaseModel

from enzo.brain.models import Message, ToolCall, ToolResult
from enzo.paths import shown
from enzo.tools.cards import Card, cards_of
from enzo.tools.files import FileToolError, Workspace
from enzo.tools.registry import ToolRegistry
from enzo.tools.shell import made_in


class FileOut(BaseModel):
    """A file that goes with a reply."""

    #: Inside the user's Enzo folder, like ``notes/plan.md``: what ``GET /files/…`` takes.
    path: str
    name: str
    #: Where it is on the user's computer, as they would type it: ``~/Enzo/notes/plan.md``.
    location: str
    bytes: int
    media_type: str


class Delivery:
    """Finds the files each turn made, in the user's Enzo folder."""

    def __init__(self, registry: ToolRegistry, workspace: Path) -> None:
        self.registry = registry
        self.workspace = Workspace(workspace)

    def of_turn(self, messages: Sequence[Message]) -> list[FileOut]:
        """The files the last turn (from its user message on) made, in the order first made."""
        start = max((i for i, m in enumerate(messages) if m.role == "user"), default=0)
        return self._files(messages[start:])

    def per_message(self, history: Sequence[Message]) -> dict[int, list[FileOut]]:
        """For a stored chat: each turn's files, keyed by the index of the turn's last
        assistant message (the reply they go with). Turns that made none are left out."""
        return per_reply(history, self._files)

    def file(self, relative: str) -> Path:
        """The real path of a file in the Enzo folder; refused outside it or in Enzo's own
        hidden folder (``FileToolError``)."""
        path = self.workspace.resolve(relative)
        if not path.is_file():
            msg = f"{relative} is not a file in your Enzo folder"
            raise FileToolError(msg)
        return path

    def _files(self, turn: Sequence[Message]) -> list[FileOut]:
        succeeded = {
            p.call_id: p
            for m in turn
            for p in m.parts
            if isinstance(p, ToolResult) and not p.is_error
        }
        paths: dict[str, None] = {}
        for m in turn:
            for p in m.parts:
                if isinstance(p, ToolCall) and p.id in succeeded:
                    path = self.registry.delivered(p)
                    if path is not None:
                        paths[path] = None
                    t = self.registry.get(p.name)
                    if t is not None and t.reports_made:
                        paths.update(dict.fromkeys(made_in(succeeded[p.id].content)))
        found: dict[Path, FileOut] = {}
        for relative in paths:
            try:
                real = self.file(relative)
            except FileToolError:
                continue  # gone by the end of the turn, or never a file Enzo may show
            if real not in found:
                found[real] = file_out(real, self.workspace)
        return list(found.values())


def cards_of_turn(messages: Sequence[Message]) -> list[Card]:
    """The cards the last turn showed (spec §10.3, ADR 0042): they go with its reply too."""
    start = max((i for i, m in enumerate(messages) if m.role == "user"), default=0)
    return cards_of(messages[start:])


def cards_per_message(history: Sequence[Message]) -> dict[int, list[Card]]:
    """For a stored chat: each turn's cards, on the reply they go with (like its files)."""
    return per_reply(history, cards_of)


def per_reply[T](
    history: Sequence[Message], found: Callable[[Sequence[Message]], list[T]]
) -> dict[int, list[T]]:
    """What ``found`` finds in each turn, keyed by the index of the turn's last assistant
    message with words (or its last assistant message). Turns with nothing are left out."""
    out: dict[int, list[T]] = {}
    starts = [i for i, m in enumerate(history) if m.role == "user"]
    bounds = zip([0, *starts], [*starts, len(history)], strict=True)
    for begin, end in bounds:
        things = found(history[begin:end])
        carrier = _carrier(history, begin, end)
        if things and carrier is not None:
            out[carrier] = things
    return out


def reply_of_message(history: Sequence[Message]) -> dict[int, int]:
    """For each user message, the index of the reply that carries what its turn shows."""
    starts = [i for i, m in enumerate(history) if m.role == "user"]
    ends = [*starts[1:], len(history)][: len(starts)]  # no user message: no turns
    replies = (
        (begin, _carrier(history, begin, end)) for begin, end in zip(starts, ends, strict=True)
    )
    return {begin: carrier for begin, carrier in replies if carrier is not None}


def _carrier(history: Sequence[Message], begin: int, end: int) -> int | None:
    replies = [i for i in range(begin, end) if history[i].role == "assistant"]
    texts = [i for i in replies if any(p.type == "text" for p in history[i].parts)]
    carriers = texts or replies
    return carriers[-1] if carriers else None


def file_out(path: Path, workspace: Workspace) -> FileOut:
    root = workspace.resolve(".", folder_ok=True)
    media = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return FileOut(
        path=path.relative_to(root).as_posix(),
        name=path.name,
        location=shown(path),
        bytes=path.stat().st_size,
        media_type=media,
    )
