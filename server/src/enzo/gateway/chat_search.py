"""``GET /conversations/search?q=``: the user's own search of their chats (EZ-10, ADR 0070).

Words and meaning, as the brain's ``search_past_chats`` (ADR 0030), over what was said in each
chat only: never pages or files a chat read, never temporary chats or the trash. Each chat comes
once, at its best turn, with the line that matched.
"""

import re
import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query, params
from pydantic import BaseModel

from enzo.gateway.conversations import ServiceDep

#: The longest line shown for a result, in characters.
LINE_CHARS = 160
_SPEAKERS = (("User: ", "You: "), ("Scheduled task: ", "Scheduled task: "), ("Enzo: ", "Enzo: "))


class ChatFound(BaseModel):
    id: uuid.UUID
    title: str | None
    #: When the matching exchange happened.
    when: datetime
    #: The line that matched, as said ("You: …" or "Enzo: …"), cut around the match.
    line: str


class ChatSearchOut(BaseModel):
    results: list[ChatFound]
    #: Searched by meaning and words; False: by words only (the model is not ready, or off).
    by_meaning: bool


def said_lines(text: str) -> list[tuple[str, str]]:
    """A stored exchange as (who said it, the line): "You: ", "Enzo: " or "Scheduled task: ",
    carried onto the lines after it."""
    said: list[tuple[str, str]] = []
    speaker = ""
    for raw in text.splitlines():
        line = " ".join(raw.split())
        for prefix, shown in _SPEAKERS:
            if line.startswith(prefix):
                speaker, line = shown, line.removeprefix(prefix)
                break
        if line:
            said.append((speaker, line))
    return said


def matching_line(said: list[tuple[str, str]], word: tuple[int, str] | None) -> str:
    """The line holding the word search matched (the first line when only the meaning matched),
    cut to ``LINE_CHARS`` around that word, who said it kept in front."""
    if not said:
        return ""
    n, at = 0, 0
    if word is not None:
        n, written = word
        found = re.search(rf"(?<!\w){re.escape(written)}(?!\w)", said[n][1])
        at = found.start() if found else 0
    who, line = said[n]
    return who + _around(line, at)


def _around(line: str, at: int) -> str:
    if len(line) <= LINE_CHARS:
        return line
    start = max(0, min(at - LINE_CHARS // 3, len(line) - LINE_CHARS + 1))
    piece = line[start : start + LINE_CHARS - 1]
    return ("…" if start else "") + piece.strip() + ("…" if start + len(piece) < len(line) else "")


def search_routes(auth: params.Depends) -> APIRouter:
    """Before ``/conversations/{id}``: "search" is not a chat id."""
    router = APIRouter(prefix="/conversations", dependencies=[auth])

    @router.get("/search")
    async def search_chats(
        s: ServiceDep,
        q: Annotated[str, Query(min_length=1, max_length=300)],
        limit: Annotated[int, Query(ge=1, le=20)] = 10,
    ) -> ChatSearchOut:
        index = s.index
        if index is None or not q.strip():
            return ChatSearchOut(results=[], by_meaning=False)
        results = []
        for h in await index.chats(q, limit=limit):
            if h.conversation_id is None:
                continue
            said = said_lines(h.text)
            word = await index.first_word([line for _, line in said], q)
            results.append(
                ChatFound(
                    id=h.conversation_id,
                    title=h.chat,
                    when=h.happened_at,
                    line=matching_line(said, word),
                )
            )
        return ChatSearchOut(results=results, by_meaning=index.by_meaning)

    return router
