"""Persona (ADR 0081): show and change Enzo's character and the name the user gave it."""

from fastapi import APIRouter, HTTPException, Request, params
from pydantic import BaseModel, ConfigDict, Field

from enzo.about import AboutChangedError, AboutError
from enzo.gateway.about import AboutOut
from enzo.gateway.playbooks import Opened, open_in_editor
from enzo.paths import shown
from enzo.persona import MAX_NAME_CHARS, MAX_PERSONA_CHARS, PRESETS, Persona


class PresetOut(BaseModel):
    id: str
    label: str
    #: One line for the picker.
    blurb: str


class PersonaOut(BaseModel):
    name: str
    preset: str
    #: Why a part of the choice is not used (a bad hand edit, own words missing); null when all is.
    problem: str | None
    presets: list[PresetOut]
    #: The user's own words (``persona.md``), as About you shows its file.
    words: AboutOut
    name_limit: int = MAX_NAME_CHARS


class PersonaEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: Left out: unchanged, so a rename never picks the character again, nor a pick renames.
    #: An empty name: Enzo.
    name: str | None = Field(default=None, max_length=4 * MAX_NAME_CHARS)
    preset: str | None = Field(default=None, max_length=32)


class WordsEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: The whole text; empty removes it. Longer texts are refused with a reason (422).
    text: str = Field(max_length=4 * MAX_PERSONA_CHARS)
    #: ``seen`` from when the user opened it: nothing is saved over a newer change.
    seen: str | None


def _persona(request: Request) -> Persona:
    persona: Persona | None = request.app.state.service.persona
    if persona is None:
        raise HTTPException(404, "The persona is not set up here")
    return persona


def _out(persona: Persona) -> PersonaOut:
    choice, words = persona.choice(), persona.words.read()
    return PersonaOut(
        name=choice.name,
        preset=choice.preset,
        problem=choice.problem,
        presets=[PresetOut(id=k, label=p.label, blurb=p.blurb) for k, p in PRESETS.items()],
        words=AboutOut(
            text=words.text,
            seen=words.seen,
            problem=words.problem,
            location=shown(persona.words.path),
            limit=persona.words.limit,
        ),
    )


def persona_routes(auth: params.Depends) -> APIRouter:
    router = APIRouter(prefix="/persona", dependencies=[auth])

    @router.get("")
    async def show(request: Request) -> PersonaOut:
        return _out(_persona(request))

    @router.put("")
    async def choose(edit: PersonaEdit, request: Request) -> PersonaOut:
        persona = _persona(request)
        try:
            persona.choose(name=edit.name, preset=edit.preset)
        except AboutError as exc:
            raise HTTPException(422, str(exc)) from exc
        return _out(persona)

    @router.put("/words")
    async def save_words(edit: WordsEdit, request: Request) -> PersonaOut:
        persona = _persona(request)
        try:
            persona.words.save(edit.text, seen=edit.seen)
        except AboutChangedError as exc:
            raise HTTPException(409, str(exc)) from exc
        except AboutError as exc:
            raise HTTPException(422, str(exc)) from exc
        return _out(persona)

    @router.post("/open")
    async def open_file(request: Request) -> Opened:
        path = _persona(request).words.ensure()
        return Opened(location=shown(path), opened=await open_in_editor(str(path)))

    return router
