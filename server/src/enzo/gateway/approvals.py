"""Approvals: answer a card, and what the user approved for this session (ADR 0049)."""

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, params
from pydantic import BaseModel, ConfigDict

from enzo.gateway.conversations import ServiceDep, _require
from enzo.store.repository import ApprovalAlreadyRecordedError, ApprovalError


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    approved: bool
    #: "session": approve this and the same kind of action in this chat until revoked, the chat
    #: is deleted or the gateway stops. Only with a yes, on a card that offers it.
    scope: Literal["once", "session"] = "once"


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
