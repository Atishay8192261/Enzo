"""Whether a company's AI may do what the user's local AI can't (ADR 0139): see it, change it."""

from fastapi import APIRouter, Request, params
from pydantic import BaseModel, ConfigDict

from enzo.brain.router import Router


class LocalAiOut(BaseModel):
    #: A local AI is set up here: without one the choice means nothing.
    used: bool
    #: The user's answer; null: not asked yet.
    companies: bool | None


class LocalAiIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    companies: bool


def local_ai_routes(auth: params.Depends) -> APIRouter:
    router = APIRouter(prefix="/local-ai", dependencies=[auth])

    def out(brains: Router) -> LocalAiOut:
        used = any(c.local and brains.available(n) for n, c in brains.config.brains.items())
        return LocalAiOut(used=used, companies=brains.companies.read())

    @router.get("")
    async def show(request: Request) -> LocalAiOut:
        return out(request.app.state.service.router)

    @router.put("")
    async def save(body: LocalAiIn, request: Request) -> LocalAiOut:
        request.app.state.service.router.companies.save(allowed=body.companies)
        return out(request.app.state.service.router)

    return router
