"""Session approvals (ADR 0049): "Approve for this session" as an explicit, revocable rule.

When the user picks it on a card, that request is approved (recorded as usual) and a rule is
added for this chat: the same kind of action (``SessionRule.key``) runs without a card until
the user revokes it (``/approvals``), the chat is deleted, or the gateway stops. Rules live
only in this process: a restart starts every chat asking again. Each call a rule lets through
still gets its own approval record, naming the request that made the rule (ADR 0014 holds:
no decision is reused, the rule is the decision and it is on record).
"""

import hashlib
import logging
import uuid
from collections.abc import Container
from dataclasses import dataclass, field
from datetime import UTC, datetime

from enzo.tools.registry import SessionRule

log = logging.getLogger("enzo.agent.grants")


@dataclass(frozen=True, slots=True)
class Grant:
    #: Short and stable, to revoke it by: ``rule_`` + a hash of the chat and the kind.
    id: str
    rule: SessionRule
    #: The tool of the request it was made on.
    tool: str
    #: The approval where the user picked "Approve for this session".
    approval: str
    since: datetime = field(default_factory=lambda: datetime.now(UTC))


class _Keys(Container[str]):
    """The kinds approved in one chat, read live (a revoke counts at once)."""

    def __init__(self, rules: dict[str, Grant]) -> None:
        self._rules = rules

    def __contains__(self, key: object) -> bool:
        return key in self._rules


class SessionGrants:
    def __init__(self) -> None:
        self._chats: dict[uuid.UUID, dict[str, Grant]] = {}

    def add(self, chat: uuid.UUID, rule: SessionRule, *, tool: str, approval: str) -> Grant:
        digest = hashlib.sha256(f"{chat}\n{rule.key}".encode()).hexdigest()[:12]
        grant = Grant(f"rule_{digest}", rule, tool, approval)
        self._chats.setdefault(chat, {})[rule.key] = grant
        # Never the rule's words: they may hold a command's text (logs carry no content, #48).
        log.info("approval.session_granted", extra={"grant": grant.id, "tool": tool})
        return grant

    def keys(self, chat: uuid.UUID) -> Container[str]:
        return _Keys(self._chats.setdefault(chat, {}))

    def get(self, chat: uuid.UUID, key: str) -> Grant | None:
        return self._chats.get(chat, {}).get(key)

    def of(self, chat: uuid.UUID) -> list[Grant]:
        return sorted(self._chats.get(chat, {}).values(), key=lambda g: g.since)

    def revoke(self, chat: uuid.UUID, grant_id: str) -> Grant | None:
        rules = self._chats.get(chat, {})
        for key, grant in list(rules.items()):
            if grant.id == grant_id:
                del rules[key]
                log.info("approval.session_revoked", extra={"grant": grant.id})
                return grant
        return None

    def end(self, chat: uuid.UUID) -> int:
        """The chat ended (deleted): its rules go with it."""
        rules = self._chats.pop(chat, {})
        ended = len(rules)
        rules.clear()  # a turn still reading this chat's rules sees none either
        if ended:
            log.info("approval.session_ended", extra={"grants": ended})
        return ended
