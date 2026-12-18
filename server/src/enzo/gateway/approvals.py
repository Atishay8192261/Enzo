"""Approvals: answer a card, and what the user approved for this session (ADR 0049)."""

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, params
from pydantic import BaseModel, ConfigDict, Field

from enzo.agent.service import ConversationService
from enzo.browser.held import ASK_TOOL, HeldSignIns, held_key
from enzo.gateway.conversations import ServiceDep, _require
from enzo.store.repository import ApprovalAlreadyRecordedError, ApprovalError


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    approved: bool
    #: "session": approve this and the same kind of action in this chat until revoked, the chat
    #: is deleted or the gateway stops. Only with a yes, on a card that offers it.
    scope: Literal["once", "session"] = "once"


class TypedSignIn(BaseModel):
    """What the user typed on a one-time sign-in card. Held in memory and used once."""

    model_config = ConfigDict(extra="forbid")

    username: str = Field(default="", max_length=300)
    password: str = Field(min_length=1, max_length=1000)


class SessionApprovalOut(BaseModel):
    """A kind of action the user approved for this session in this chat."""

    id: str
    #: The kind, in plain words: "pytest in ~/code/calc".
    words: str
    since: datetime


def approval_routes(auth: params.Depends) -> APIRouter:
    router = APIRouter(prefix="/conversations", dependencies=[auth])

    @router.post("/{conversation_id}/approvals/{approval_id}", status_code=204)
    async def decide(
        conversation_id: uuid.UUID, approval_id: str, body: Decision, s: ServiceDep
    ) -> None:
        await _require(s, conversation_id)
        if body.approved and await _login_card(s, conversation_id, approval_id) is not None:
            # A yes alone gives the step nothing to fill: the card's details come with it.
            msg = "this card signs in with details you type: send them to its login answer"
            raise HTTPException(409, msg)
        try:
            await s.decide(
                conversation_id,
                approval_id,
                approved=body.approved,
                session=body.scope == "session",
            )
        except ApprovalAlreadyRecordedError:
            return
        except ApprovalError as exc:
            raise HTTPException(409, str(exc)) from exc

    @router.post("/{conversation_id}/approvals/{approval_id}/login", status_code=204)
    async def sign_in_once(
        conversation_id: uuid.UUID,
        approval_id: str,
        body: TypedSignIn,
        s: ServiceDep,
        request: Request,
    ) -> None:
        """Answer a one-time sign-in card (Hark gap 2): the details wait in memory for the step,
        which fills them once. Never stored, logged or put in the chat."""
        await _require(s, conversation_id)
        arguments = await _login_card(s, conversation_id, approval_id)
        held: HeldSignIns | None = getattr(request.app.state, "held_sign_ins", None)
        key = held_key(str(conversation_id), arguments) if arguments is not None else None
        if key is None or held is None:
            raise HTTPException(409, "this card is not a sign-in waiting for an answer")
        held.hold(key, body.username, body.password)
        try:
            await s.decide(conversation_id, approval_id, approved=True)
        except ApprovalError as exc:
            held.take(key)  # the step will not run: drop the details now
            raise HTTPException(409, str(exc)) from exc

    @router.get("/{conversation_id}/session-approvals")
    async def session_approvals(
        conversation_id: uuid.UUID, s: ServiceDep
    ) -> list[SessionApprovalOut]:
        """Oldest first."""
        await _require(s, conversation_id)
        return [
            SessionApprovalOut(id=g.id, words=g.rule.words, since=g.since)
            for g in s.grants.of(conversation_id)
        ]

    @router.delete("/{conversation_id}/session-approvals/{grant_id}", status_code=204)
    async def revoke_session_approval(
        conversation_id: uuid.UUID, grant_id: str, s: ServiceDep
    ) -> None:
        """Enzo asks again for that kind of action, from the next one on."""
        await _require(s, conversation_id)
        if s.grants.revoke(conversation_id, grant_id) is None:
            raise HTTPException(404, "nothing like that is approved for this session")

    return router


async def _login_card(
    s: ConversationService, conversation_id: uuid.UUID, approval_id: str
) -> dict[str, object] | None:
    """The arguments of a one-time sign-in card still waiting for an answer, else None."""
    for row in await s.store.pending_approvals(conversation_id):
        if row.id == approval_id and row.tool == ASK_TOOL:
            return dict(row.arguments or {})
    return None
