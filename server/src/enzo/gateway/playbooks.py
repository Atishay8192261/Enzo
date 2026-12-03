"""The user's playbooks (ADR 0050): list, show, open in their editor, delete."""

import asyncio
import logging
import os
import shutil
import sys
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, params
from pydantic import BaseModel

from enzo.paths import shown
from enzo.skills.user import Entry, PlaybookError, Playbooks

log = logging.getLogger("enzo.gateway.playbooks")


class PlaybookOut(BaseModel):
    name: str
    title: str | None
    when: str | None
    #: "yours": a file in the user's folder; "built-in": Enzo's read-only default.
    source: Literal["yours", "built-in"]
    #: The user's file replaces the built-in playbook of the same name.
    replaces_builtin: bool
    #: Where the user's file is, as they would type it; null for a built-in.
    location: str | None
    #: Why the user's file is not followed (it does not load); null when it is.
    problem: str | None


class PlaybookText(PlaybookOut):
    text: str


class PlaybooksOut(BaseModel):
    #: The user's folder, as they would type it.
    folder: str
    playbooks: list[PlaybookOut]


class Opened(BaseModel):
    location: str
    #: An editor was started for it on this computer.
    opened: bool


def _playbooks(request: Request) -> Playbooks:
    books: Playbooks | None = request.app.state.service.playbooks
    if books is None:
        raise HTTPException(404, "playbooks are not set up here")
    return books


def playbook_routes(auth: params.Depends) -> APIRouter:
    router = APIRouter(prefix="/playbooks", dependencies=[auth])

    @router.get("")
    async def list_playbooks(request: Request) -> PlaybooksOut:
        books = _playbooks(request)
        return PlaybooksOut(
            folder=shown(books.folder), playbooks=[_out(e) for e in books.entries()]
        )

    @router.get("/{name}")
    async def show(name: str, request: Request) -> PlaybookText:
        try:
            text, entry = _playbooks(request).text(name)
        except PlaybookError as exc:
            raise HTTPException(404, str(exc)) from exc
        return PlaybookText(**_out(entry).model_dump(), text=text)

    @router.post("/{name}/open")
    async def open_in_editor(name: str, request: Request) -> Opened:
        """The user's own file (made from the built-in one first), opened in the computer's
        editor for text files when there is one."""
        books = _playbooks(request)
        try:
            path = books.editable(name)
        except PlaybookError as exc:
            raise HTTPException(404, str(exc)) from exc
        books.refresh(request.app.state.service.registry)
        return Opened(location=shown(path), opened=await _open(str(path)))

    @router.delete("/{name}", status_code=204)
    async def delete(name: str, request: Request) -> None:
        books = _playbooks(request)
        try:
            books.delete(name)
        except PlaybookError as exc:
            raise HTTPException(409, str(exc)) from exc
        books.refresh(request.app.state.service.registry)

    return router


def _out(e: Entry) -> PlaybookOut:
    return PlaybookOut(
        name=e.name,
        title=e.skill.title if e.skill else None,
        when=e.skill.when if e.skill else None,
        source=e.source,
        replaces_builtin=e.replaces_builtin,
        location=shown(e.path) if e.path else None,
        problem=e.error,
    )


async def _open(path: str) -> bool:
    """macOS: the default text editor (``open -t``); Linux: ``xdg-open``. No editor: False."""
    if os.environ.get("ENZO_NO_EDITOR"):
        return False
    command = ["open", "-t", path] if sys.platform == "darwin" else ["xdg-open", path]
    if shutil.which(command[0]) is None:
        return False
    try:
        proc = await asyncio.create_subprocess_exec(
            *command,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        async with asyncio.timeout(10):
            return await proc.wait() == 0
    except (OSError, TimeoutError):
        log.warning("playbook.open_failed")
        return False
