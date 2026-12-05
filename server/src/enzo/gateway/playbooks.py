"""The user's playbooks (ADR 0050): list, show, edit (in the app or their editor), delete."""

import asyncio
import logging
import os
import shutil
import sys
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, params
from pydantic import BaseModel, ConfigDict, Field

from enzo.paths import shown
from enzo.skills import SkillError
from enzo.skills.user import MAX_PLAYBOOK_CHARS, Entry, PlaybookError, Playbooks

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
    #: The user's file as shown (a hash; null: there is none yet): send it back with an edit.
    seen: str | None


class PlaybookEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: The whole file, as the user typed it.
    text: str = Field(min_length=1, max_length=MAX_PLAYBOOK_CHARS)
    #: ``seen`` from when the user opened it: nothing is saved over a newer change.
    seen: str | None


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
            return _text(_playbooks(request), name)
        except PlaybookError as exc:
            raise HTTPException(404, str(exc)) from exc

    @router.put("/{name}")
    async def save(name: str, edit: PlaybookEdit, request: Request) -> PlaybookText:
        """The user's own edit, typed in the app (a built-in one becomes their copy). Saved only
        if it loads and the file is still what they opened."""
        books = _playbooks(request)
        try:
            books.save(name, edit.text, seen=edit.seen)
        except SkillError as exc:
            raise HTTPException(422, str(exc)) from exc
        except PlaybookError as exc:
            raise HTTPException(409, str(exc)) from exc
        books.refresh(request.app.state.service.registry)
        return _text(books, name)

    @router.post("/{name}/open")
    async def open_file(name: str, request: Request) -> Opened:
        """The user's own file (made from the built-in one first), opened in the computer's
        editor for text files when there is one."""
        books = _playbooks(request)
        try:
            path = books.editable(name)
        except PlaybookError as exc:
            raise HTTPException(404, str(exc)) from exc
        books.refresh(request.app.state.service.registry)
        return Opened(location=shown(path), opened=await open_in_editor(str(path)))

    @router.delete("/{name}", status_code=204)
    async def delete(name: str, request: Request, seen: str | None = None) -> None:
        """The user's file. The web app sends what it showed (``seen``); the terminal asks by
        name, right before."""
        books = _playbooks(request)
        try:
            books.delete(name, seen=seen)
        except PlaybookError as exc:
            raise HTTPException(409, str(exc)) from exc
        books.refresh(request.app.state.service.registry)

    return router


def _text(books: Playbooks, name: str) -> PlaybookText:
    # The hash of the very bytes shown: a save or delete is refused over any other words.
    text, entry, seen = books.text(name)
    return PlaybookText(**_out(entry).model_dump(), text=text, seen=seen)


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


async def open_in_editor(path: str) -> bool:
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
