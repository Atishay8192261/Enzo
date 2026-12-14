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
_WORD = re.compile(r"\w{3,}")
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


def matching_line(text: str, query: str) -> str:
    """The first line of a turn that holds a word of the question (its first line when only the
    meaning matched), cut to ``LINE_CHARS`` around that word, who said it kept in front."""
    words = [w.casefold() for w in _WORD.findall(query)]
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
    for who, line in said:
        at = min((p for w in words if (p := line.casefold().find(w)) >= 0), default=-1)
        if at >= 0:
            return who + _around(line, at)
    return said[0][0] + _around(said[0][1], 0) if said else ""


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
        hits = await index.chats(q, limit=limit)
        return ChatSearchOut(
            results=[
                ChatFound(
                    id=h.conversation_id,
                    title=h.chat,
                    when=h.happened_at,
                    line=matching_line(h.text, q),
                )
                for h in hits
                if h.conversation_id is not None
            ],
            by_meaning=index.by_meaning,
        )

    return router
