"""``POST /conversations/{id}/export``: a chat as Markdown in ``~/Enzo/Exports`` (ADR 0069).

The file is kept in the Library (a temporary chat's is not, ADR 0065) and comes back like a file a
reply made: the terminal shows its line, the web app downloads it through ``GET /files/{path}``.
"""

import contextlib
import uuid
from datetime import UTC, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, HTTPException, params
from pydantic import BaseModel, ConfigDict, Field

from enzo.agent import export
from enzo.agent.delivery import FileOut, cards_per_message, file_out
from enzo.agent.service import ConversationService
from enzo.brain.models import Message
from enzo.gateway.conversations import ServiceDep
from enzo.gateway.library import _free, _library, safe_name
from enzo.gateway.usage import per_turn
from enzo.library import LibraryError
from enzo.tools.focus import focused


class ExportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    #: The user's zone, for the times in the file (``Europe/London``); UTC when unknown.
    timezone: str | None = Field(default=None, max_length=64)


def export_routes(auth: params.Depends) -> APIRouter:
    router = APIRouter(prefix="/conversations", dependencies=[auth])

    @router.post("/{conversation_id}/export", status_code=201)
    async def export_chat(conversation_id: uuid.UUID, body: ExportIn, s: ServiceDep) -> FileOut:
        info = await s.store.conversation(conversation_id)
        if info is None:
            raise HTTPException(404, "no such chat")
        history = await s.store.history(conversation_id)
        if not any(m.role == "user" for m in history):
            raise HTTPException(409, "This chat has nothing in it yet.")
        library = _library(s.library)
        now = datetime.now(UTC)
        title = info.title or export.first_words(history) or "Chat"
        text = export.chat_markdown(
            title=title,
            history=history,
            times=await _times(s, conversation_id, history),
            origins=await s.store.origins(conversation_id),
            label=focused(s.registry, list(s.registry.toolboxes())).activity,
            decisions={
                a.call_id: export.Decision(a.approved, a.summary, a.scope)
                for a in await s.store.approvals(conversation_id)
                if a.call_id
            },
            files=s.delivery.per_message(history) if s.delivery else {},
            cards=cards_per_message(history),
            zone=_zone(body.timezone),
            now=now,
        )
        reserved = await library.paths()  # a kept file moved away still holds its name
        name = safe_name(export.file_name(title, now.astimezone(_zone(body.timezone))))
        target = _free(library.workspace, f"{export.FOLDER}/{name}", reserved)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.touch(mode=0o600)  # the chat is the user's alone: never readable by others
        target.write_text(text, encoding="utf-8")
        made = file_out(target, library.workspace)
        if not info.temporary:
            with contextlib.suppress(LibraryError):
                await library.keep(made.path, origin="marked", conversation_id=conversation_id)
        return made

    return router


async def _times(
    s: ConversationService, conversation_id: uuid.UUID, history: list[Message]
) -> list[datetime]:
    """When each message was saved; a user's message, when its turn started (as the apps show
    it): a turn's messages are saved together when it ends."""
    times = await s.store.message_times(conversation_id)
    turns = per_turn(
        await s.store.saves(conversation_id), await s.store.brain_calls(conversation_id)
    )
    starts = iter(turns)
    for i, message in enumerate(history):
        if message.role != "user":
            continue
        calls = next(starts, [])
        if calls and i < len(times):
            times[i] = min(c.started_at for c in calls)
    return times


def _zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")
