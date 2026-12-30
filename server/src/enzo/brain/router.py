"""Pick a brain per task, try one recorded fallback, account for every call (spec §1.3.3 to §1.3.5).

Rules this module enforces:
- the route comes from configuration and is logged: task → tier → the tier's brain from the
  providers the user connected (ADR 0010);
- a conversation stays with one provider (stable hash), so different conversations spread across
  providers and prompt caches stay warm;
- the fallback is the next connected provider's brain of the same tier, never a weaker one when a
  same-tier brain exists;
- a failure that may pass is tried again first, three times at most, waiting as long as the
  provider asks (ADR 0139); a used-up plan limit is not;
- only rate-limit, server, connection and timeout failures fall back, exactly once;
- both only before the first token: a reply that broke off goes on in the loop, which has its words;
- every attempt, failed or not, becomes a ``CallRecord`` with tokens, latency and cost (or None);
- a prompt with an image goes only to brains that can see it, each getting its own copy sized to
  its limits (ADR 0033); when none can, nothing is sent and the user is told why.
"""

import asyncio
import hashlib
import logging
import time
from collections import Counter
from collections.abc import AsyncIterator, Callable, Collection, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from functools import partial
from typing import TYPE_CHECKING, Literal, Protocol

from enzo.brain.companies import Companies
from enzo.brain.config import TIERS, BrainConfig, BrainsConfig, TaskKind, Tier
from enzo.brain.errors import NO_ANSWER, BrainError, ProviderServerError
from enzo.brain.factory import build_brain, has_key
from enzo.brain.models import (
    BrainResponse,
    Message,
    Sight,
    StreamDone,
    TextDelta,
    TextPart,
    ToolChoice,
    ToolSpec,
    looks,
    offered_to,
    unseen,
)
from enzo.brain.pricing import cost_usd
from enzo.brain.provider import BrainProvider
from enzo.tries import Tries

if TYPE_CHECKING:
    from enzo.images.store import ImageStore

log = logging.getLogger("enzo.brain.router")


@dataclass(frozen=True, slots=True)
class CallRecord:
    """One brain call, as spec §1.3.5 requires it to be recorded."""

    brain: str
    provider: str
    model: str
    task: str
    attempt: int
    started_at: datetime
    latency_ms: float
    outcome: str  # "ok" or the canonical error kind
    input_tokens: int = 0
    output_tokens: int = 0
    cached_input_tokens: int = 0
    cache_write_input_tokens: int = 0
    cost_usd: float | None = None  # None means the provider publishes no price: unknown, not free
    error: str | None = None
    fallback_from: str | None = None
    #: "plan": paid by the user's subscription (a ChatGPT sign-in), so no per-token cost exists.
    billing: Literal["usage", "plan"] = "usage"
    #: A plan call: what it would have cost on an API key at the brain's published price
    #: (#92), so users learn what heavy tasks cost. None for usage calls or without a price.
    api_cost_usd: float | None = None
    #: Time from the call's start to its first word of text; None when it sent no text (a
    #: reply that only calls tools). Logged and measured by evals; not stored in the ledger.
    first_token_ms: float | None = None


class Ledger(Protocol):
    def record(self, record: CallRecord) -> None: ...


@dataclass
class InMemoryLedger:
    records: list[CallRecord] = field(default_factory=list)

    def record(self, record: CallRecord) -> None:
        self.records.append(record)


@dataclass(frozen=True, slots=True)
class RoutePlan:
    task: TaskKind
    tier: Tier
    primary: str
    fallback: str | None
    reason: str


#: No new try of a call starts this long after its first one: a reply may think for a minute or
#: two before it breaks, but one that stayed silent to the end (5 minutes) is not asked again.
TRY_FOR_S = 4 * 60.0
#: What the user reads when a local model gave no answer (ADR 0137).
LOCAL_AWAY = "Your local AI didn't answer. Start it or pick another model."
#: Nearest tiers first when a provider has no brain in the asked tier: stronger before weaker.
_NEAREST: dict[Tier, tuple[Tier, ...]] = {
    "fast": ("fast", "balanced", "powerful"),
    "balanced": ("balanced", "powerful", "fast"),
    "powerful": ("powerful", "balanced", "fast"),
}


class NoBrainAvailableError(BrainError):
    """No connected account can serve this request. Nothing was sent to any provider."""

    kind = "not_connected"

    def __init__(self, message: str) -> None:
        super().__init__(message, provider="none", model="none")


class LocalAwayError(BrainError):
    """Auto has a chat of a local model that is not connected now (ADR 0137)."""

    kind = "connection"

    def __init__(self) -> None:
        super().__init__(LOCAL_AWAY, provider="none", model="none")


class CantSeeImagesError(BrainError):
    """The request has an image and no brain it may go to can see images. Nothing was sent, and
    the image was not dropped: the user is told what to do instead (ADR 0033)."""

    kind = "no_vision"

    def __init__(self, message: str) -> None:
        super().__init__(message, provider="none", model="none")


@dataclass(frozen=True, slots=True)
class RoutedResponse:
    response: BrainResponse
    brain: str
    attempts: tuple[CallRecord, ...]


@dataclass(frozen=True, slots=True)
class RoutedDone:
    """Last event of a routed stream."""

    routed: RoutedResponse


class AllBrainsFailedError(Exception):
    """The primary and its fallback both failed. Lists what was tried (spec §1.3.4 step 3)."""

    kind = "all_brains_failed"

    def __init__(self, attempts: Sequence[CallRecord], errors: Sequence[BrainError]) -> None:
        self.attempts = tuple(attempts)
        #: One of them may answer later, and how soon the first of those may be asked.
        waits = [e.wait_s for e in errors if e.passing]
        self.passing, self.wait_s = bool(waits), min(waits, default=0.0)
        tried = Counter(
            f"{a.brain} ({a.provider}/{a.model}): {a.outcome}: {a.error}" for a in self.attempts
        )
        each = (f"{what} ({n} times)" if n > 1 else what for what, n in tried.items())
        super().__init__(f"all brains failed: {'; '.join(each)}")


class PromptOverBudgetError(Exception):
    """The prompt plus reserved output exceeds the task budget: compact first (spec §1.3.5, §5)."""

    def __init__(
        self, *, brain: str, prompt_tokens: int, max_output_tokens: int, budget: int
    ) -> None:
        self.brain = brain
        self.prompt_tokens = prompt_tokens
        self.max_output_tokens = max_output_tokens
        self.budget = budget
        super().__init__(
            f"{brain}: prompt {prompt_tokens} + output reserve {max_output_tokens} "
            f"exceeds budget {budget}"
        )


type BrainFactory = Callable[[BrainConfig], BrainProvider]
#: Whether a brain's provider has credentials (a connected account or an environment key).
type Availability = Callable[[BrainConfig], bool]


#: Before a model's name in an ``affinity``: a company may have the same name.
A_MODEL = "="


def routes_as(chat: str, *companies: str) -> str:
    """The ``affinity`` of a chat: its id, and the companies that answered in it, the last one
    first."""
    return f"{chat}@{','.join(companies)}" if companies else chat


def companies_of(affinity: str | None) -> list[str]:
    """The companies in an ``affinity``, the last one first."""
    return [c for c in (affinity or "").partition("@")[2].split(",") if c]


def classify(config: BrainsConfig, messages: Sequence[Message]) -> tuple[TaskKind, str]:
    """The task of a turn, from explicit rules and no model call (spec §1.3.3), with the reason.

    The user's own words are the first text part of the latest user message (ADR 0007 puts context
    and memory after them), so a resumed turn classifies exactly like the turn it continues.
    """
    words = next((m.parts[0] for m in reversed(messages) if m.role == "user" and m.parts), None)
    size = len(words.text) if isinstance(words, TextPart) else 0
    limit = config.routing.classify.long_message_chars
    if limit is not None and size > limit:
        return "hard", f"message of {size} characters > {limit}: long-document reasoning"
    return "streaming", "live reply"


def billing_of(brain: BrainProvider) -> Literal["usage", "plan"]:
    """ "plan" for a brain on the user's subscription (Sign in with ChatGPT), else "usage"."""
    return "plan" if getattr(brain, "billing", "usage") == "plan" else "usage"


@dataclass(frozen=True, slots=True)
class _Attempt:
    brain: str
    task: str
    number: int
    primary: str
    started_at: datetime
    started: float
    #: Who pays for this brain, known before the call: a failed or stopped call on the
    #: user's ChatGPT plan is still the plan's, never an unknown per-token cost (#43).
    billing: Literal["usage", "plan"] = "usage"

    @property
    def fallback_from(self) -> str | None:
        return self.primary if self.brain != self.primary else None


class Router:
    def __init__(
        self,
        config: BrainsConfig,
        *,
        build: BrainFactory = build_brain,
        available: Availability = has_key,
        ledger: Ledger | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        images: "ImageStore | None" = None,
        companies: Companies | None = None,
    ) -> None:
        self._config = config
        self._build = build
        self._available = available
        self.ledger: Ledger = ledger if ledger is not None else InMemoryLedger()
        self._clock = clock
        self._live: dict[str, BrainProvider] = {}
        #: Where images live: each call gets its brain's own copy of every image in the prompt.
        self.images = images
        #: Whether a company's AI may do what a local one can't: the user's one answer.
        self.companies = companies or Companies()

    @property
    def config(self) -> BrainsConfig:
        return self._config

    def forget(self, provider: str) -> None:
        """Drop built adapters for a provider, so a new or removed key takes effect at once."""
        for name in [n for n in self._live if self._config.brains[n].provider_name == provider]:
            del self._live[name]

    def available(self, name: str) -> bool:
        """Whether this brain's provider has credentials right now."""
        return self._available(self._config.brains[name])

    def brain(self, name: str) -> BrainProvider:
        """Adapters are built on first use, so a missing key only matters for brains in use."""
        if name not in self._live:
            self._live[name] = self._build(self._config.brains[name])
        return self._live[name]

    def plan(
        self,
        task: TaskKind,
        *,
        override: str | None = None,
        affinity: str | None = None,
        quiet: bool = False,
        vision: Sight = False,
        provider: str | None = None,
    ) -> RoutePlan:
        """Choose a primary and one fallback. ``override`` is a brain or a tier the user picked;
        ``affinity`` (the conversation id) keeps a conversation with one provider. ``quiet``: a
        look ahead (e.g. at the budget) that sends nothing, so it is not logged as a route.
        ``vision``: the prompt has an image, so only brains that can see are chosen. One from
        before in the chat asks for them, and goes on without when there is none, or when only
        another company has one (ADR 0136).
        ``provider``: only this one's brains, with no fallback to another's."""
        if vision == "before":
            look = partial(self.plan, task, override=override, affinity=affinity, provider=provider)
            try:
                sees = look(vision=True, quiet=True).primary
            except CantSeeImagesError:
                return look(vision=False, quiet=quiet)
            left = self._leaves(sees, look(quiet=True).primary, affinity)
            return look(vision=not left, quiet=quiet)
        brains = self._config.brains
        if override is not None and override not in brains and override not in TIERS:
            msg = f"unknown brain or tier {override!r}"
            raise KeyError(msg)
        order = [p for p in self._providers(affinity) if provider in (None, p)]
        if override in brains:
            chosen = brains[override]
            if vision and not self._config.sees(override):
                raise CantSeeImagesError(self._cant_see(override))
            others = [p for p in order if p != chosen.provider_name]
            among = self._reach(affinity, override)
            backup = self._candidates(chosen.tier, others, vision=vision, among=among)
            plan = RoutePlan(
                task,
                chosen.tier,
                override,
                backup[0][0] if backup else None,
                "selected by user",
            )
        else:
            tier: Tier = override if override in TIERS else self._config.tier_of(task)
            first = self._config.routing.made_for.get(task, ()) if override is None else ()
            company = self._company(affinity)
            among = self._reach(affinity)
            find = partial(self._candidates, tier, order, first=first, stays=company, among=among)
            candidates = find(vision=vision)
            if not candidates:
                raise self._nobody(find() if vision else [], among)
            if override is None:  # the chat stays, even where another has a stronger model for this
                candidates.sort(key=lambda c: brains[c[0]].provider_name != company)
            (primary, got), rest = candidates[0], candidates[1:]
            among = self._reach(affinity, primary)
            backup = [c for c in rest if among is None or c[0] in among]
            why = "selected by user" if override else f"task {task}"
            reason = f"tier {tier} ({why}); providers in order: {', '.join(order)}"
            if got != tier:
                reason += f"; {brains[primary].provider_name} has no {tier} brain, using {got}"
            if vision:
                reason += "; the prompt has an image: only brains that can see"
            plan = RoutePlan(task, tier, primary, backup[0][0] if backup else None, reason)
        if quiet:
            return plan
        log.info(
            "route",
            extra={
                "task": task,
                "tier": plan.tier,
                "primary": plan.primary,
                "fallback": plan.fallback,
                "reason": plan.reason,
            },
        )
        return plan

    def _reach(self, affinity: str | None, picked: str | None = None) -> set[str] | None:
        """The brains that a chat may go to; None: any (ADR 0137, the one place for its rule).
        Once a local model answered in it, or is ``picked`` for it, only local ones, and those of
        the company the user picked a model of: ``picked``, or the one that answered last. A
        company in no catalogue any more may have been a local model too."""
        brains = self._config.brains
        local = {n for n, c in brains.items() if c.local}

        def of(company: str) -> set[str]:
            return {n for n, c in brains.items() if company in (A_MODEL + n, c.provider_name)}

        had = [of(company) for company in companies_of(affinity)]
        if picked not in local and not any(not own or own & local for own in had):
            return None
        if picked is None:  # one name for a local model and a company: it may have been the local
            return local if had[0] & local else local | had[0]
        return local if picked in local else local | of(brains[picked].provider_name)

    def _nobody(self, blind: Sequence[tuple[str, Tier]], among: set[str] | None) -> BrainError:
        """Why no model may take a prompt. ``blind``: those that could, but for its image."""
        if blind:
            return CantSeeImagesError(self._cant_see(blind[0][0] if among else None))
        if among is not None:
            return LocalAwayError()
        return NoBrainAvailableError(_nothing_connected(self._config))

    def no_answer(self, exc: BrainError | AllBrainsFailedError) -> str | None:
        """The words when no model of this chat could take the message: the local one gave no
        answer, or none sees its image. None for any other failure."""
        if isinstance(exc, LocalAwayError | CantSeeImagesError):
            return str(exc)
        tried = [a for a in exc.attempts if isinstance(a, CallRecord)]
        if not tried or not all(self._config.brains[a.brain].local for a in tried):
            return None
        if tried[-1].outcome not in NO_ANSWER:
            return None
        return LOCAL_AWAY

    def _leaves(self, sees: str, stays: str, affinity: str | None) -> bool:
        """Going to ``sees`` for an old image would take the chat from the company that has it,
        which can go on with ``stays``."""
        company = self._company(affinity)
        brains = self._config.brains
        return brains[sees].provider_name != company == brains[stays].provider_name

    def _company(self, affinity: str | None) -> str:
        """The one that has the chat, which Auto goes on with; "" before a reply. The chat may name
        a model of it instead: the one that a stronger one stood in for."""
        name = next(iter(companies_of(affinity)), "")
        brain = self._config.brains.get(name[1:]) if name.startswith(A_MODEL) else None
        return brain.provider_name if brain else name

    def _providers(self, affinity: str | None) -> list[str]:
        """Connected providers. A chat that one has answered goes on with it, however many are
        connected since; a new one starts by a stable hash of its id: an even spread."""
        names = sorted(
            {c.provider_name for c in self._config.brains.values() if self._available(c)}
        )
        if not names or affinity is None:
            return names
        chat, company = affinity.partition("@")[0], self._company(affinity)
        return sorted(
            names, key=lambda n: (n != company, hashlib.sha256(f"{chat} {n}".encode()).digest())
        )

    def _candidates(
        self,
        tier: Tier,
        providers: Sequence[str],
        *,
        vision: bool = False,
        first: Sequence[str] = (),
        stays: str = "",
        among: set[str] | None = None,
    ) -> list[tuple[str, Tier]]:
        """Per provider: its recommended brain of the nearest tier it has. A weaker brain comes
        only when no provider has a better one (§1.3.4). Before that, the provider the chat
        ``stays`` with, then those with a brain of just this tier (an everyday question needs no
        strongest one), in provider order.
        ``vision``: only brains that can see images. ``first``: brains made for the task.
        ``among``: only these (``_reach``)."""
        out: list[tuple[str, Tier]] = []
        for provider in providers:
            own = [
                (n, c)
                for n, c in self._config.brains.items()
                if c.provider_name == provider
                and self._available(c)
                and (among is None or n in among)
                and (not vision or self._config.sees(n))
            ]
            for want in _NEAREST[tier]:
                fits = [n for n, c in own if c.tier == want]
                picks = (
                    [n for n in first if n in fits]
                    or [n for n in fits if self._config.brains[n].recommended]
                    or fits
                )
                if picks:
                    out.append((picks[0], want))
                    break

        def rank(found: tuple[str, Tier]) -> tuple[bool, bool, bool]:
            name, got = found
            home = self._config.brains[name].provider_name == stays
            return TIERS.index(got) < TIERS.index(tier), not home, got != tier

        return sorted(out, key=rank)  # stable

    def still_up(self, up: str, began: str) -> bool:
        """Whether a job that went from ``began`` up to ``up`` may go on there: not once the user
        took back that a company may do what a local one can't."""
        brains = self._config.brains
        if up not in brains:
            return False
        stays = brains[up].local or (began in brains and not brains[began].local)
        return stays or self.companies.read() is not False

    def next_up(
        self,
        was: str | None,
        task: TaskKind,
        affinity: str | None,
        *,
        tried: Collection[str] = (),
        vision: bool = False,
    ) -> tuple[str, bool] | None:
        """Who goes on with a job that ``was`` could not do (None: no model of this chat could
        take it), and whether the user has to be asked first (ADR 0140). The nearest stronger one
        of its company; after a local model the stronger local ones, then a company's from the
        same strength up, unless the user said no. ``vision``: it could not see an image, so any
        that sees will do."""
        brains, among = self._config.brains, self._reach(affinity, was)
        mine = brains[was] if was else None
        tier = mine.tier if mine else self._config.tier_of(task)
        # It gave nothing at all, so one that is not stronger may do, too.
        nothing = was is None or (vision and not self._config.sees(was))
        said, order = self.companies.read(), self._providers(affinity)
        found = []
        for name, brain in brains.items():
            if mine is None or mine.local:
                same = brain.local
            elif brain.provider_name == mine.provider_name:
                same = True
            else:
                continue
            beyond = among is not None and name not in among and not said
            up = TIERS.index(brain.tier) - TIERS.index(tier)
            # Of two as strong, the one its company recommends may do better, after the stronger.
            even = up == 0 and (not same or brain.recommended > (mine or brain).recommended)
            if (
                name in (was, *tried)
                or not self._available(brain)
                or (vision and not self._config.sees(name))
                or (beyond and said is False)
                or not (up > 0 or even or nothing)
            ):
                continue
            rank = (not same, up < 0, same and even, abs(up), order.index(brain.provider_name))
            found.append((*rank, not brain.recommended, name, beyond))
        return min(found)[6:] if found else None

    def has_reader(self, *, override: str | None, affinity: str | None) -> bool:
        """Whether this chat's company has another model to hand reading to, never a stronger
        one. Never when the user picked the model: it does everything itself."""
        if override is not None:
            return False
        try:
            lead = self.plan("streaming", affinity=affinity, quiet=True).primary
            home = self._config.brains[lead].provider_name
            reader = self.plan("reading", affinity=affinity, quiet=True, provider=home).primary
        except BrainError:
            return False
        tiers = [TIERS.index(self._config.brains[n].tier) for n in (reader, lead)]
        return reader != lead and tiers[0] <= tiers[1]

    def can_see(
        self,
        task: TaskKind,
        *,
        override: str | None = None,
        affinity: str | None = None,
        vision: Sight = False,
    ) -> bool:
        """Whether this route's brain sees images (tools that show the brain an image are only
        offered then). False when no brain is available: the call will say why."""
        try:
            plan = self.plan(task, override=override, affinity=affinity, quiet=True, vision=vision)
        except (BrainError, KeyError):
            return False
        return self._config.sees(plan.primary)

    def _cant_see(self, pinned: str | None) -> str:
        """What to do when a message has an image and its route cannot see it (§10.3 words)."""
        seeing = [
            n for n, c in self._config.brains.items() if self._available(c) and self._config.sees(n)
        ]
        if pinned is not None:
            label = self._config.brains[pinned].model
            if seeing:
                return f"{label} can't see images. Pick a model that can, or remove the image."
            return (
                f"{label} can't see images, and none of your connected models can, so nothing "
                "was sent. Connect one that can (Claude or ChatGPT: /login), or send the "
                "message without the image."
            )
        return (
            "None of your connected models can see images, so nothing was sent. Connect one that "
            "can (Claude or ChatGPT: /login), or send the message without the image."
        )

    async def chat(  # noqa: PLR0913 - keyword-only call settings
        self,
        task: TaskKind,
        messages: Sequence[Message],
        *,
        tools: Sequence[ToolSpec] = (),
        tool_choice: ToolChoice = "auto",
        max_output_tokens: int,
        override: str | None = None,
        affinity: str | None = None,
        budget_tokens: int | None = None,
        fallback: bool = True,
        label: str | None = None,
    ) -> RoutedResponse:
        done: RoutedDone | None = None
        async for event in self.stream(
            task,
            messages,
            tools=tools,
            tool_choice=tool_choice,
            max_output_tokens=max_output_tokens,
            override=override,
            affinity=affinity,
            budget_tokens=budget_tokens,
            fallback=fallback,
            label=label,
        ):
            if isinstance(event, RoutedDone):
                done = event
        if done is None:  # stream() always ends in RoutedDone or raises; guard regardless
            msg = "routed stream ended without a result"
            raise RuntimeError(msg)
        return done.routed

    async def stream(  # noqa: PLR0913 - keyword-only call settings
        self,
        task: TaskKind,
        messages: Sequence[Message],
        *,
        tools: Sequence[ToolSpec] = (),
        tool_choice: ToolChoice = "auto",
        max_output_tokens: int,
        override: str | None = None,
        affinity: str | None = None,
        budget_tokens: int | None = None,
        fallback: bool = True,
        label: str | None = None,
        provider: str | None = None,
        instead_of: str | None = None,
        try_for_s: float = TRY_FOR_S,
    ) -> AsyncIterator[TextDelta | RoutedDone]:
        """``fallback=False``: this brain only, e.g. a summary that must stay with the
        conversation's provider. ``label``: the task as the ledger records it ("compact").
        ``provider``: as in ``plan``. ``instead_of``: the brain that could not do this job (ADR
        0140): the ledger says so, as for one that was down, and the chat stays with that one.
        ``try_for_s``: 0 asks each model once, for a caller that has a wait of its own."""
        vision = looks(messages)
        plan = self.plan(
            task, override=override, affinity=affinity, vision=vision, provider=provider
        )
        attempts: list[CallRecord] = []
        failed: list[BrainError] = []
        others = [plan.fallback] if plan.fallback and fallback else []
        name, tries = plan.primary, Tries(try_for_s)
        while True:
            number = len(attempts) + 1
            attempt = _Attempt(
                name,
                label or task,
                number,
                instead_of or plan.primary,
                self._clock(),
                time.perf_counter(),
            )
            emitted = False
            first: float | None = None  # ms to the first word of text
            try:
                # Inside the try: a fallback brain with no key must still be recorded as tried.
                brain = self.brain(name)
                attempt = replace(attempt, billing=billing_of(brain))
                sent = await self.attach(name, messages) if vision else messages
                offered = offered_to(brain.capabilities.tool_search, tools)
                if budget_tokens is not None:
                    await self._check_budget(
                        name, brain, sent, offered, max_output_tokens, budget_tokens
                    )
                async for event in brain.stream(
                    sent,
                    tools=offered,
                    tool_choice=tool_choice,
                    max_output_tokens=max_output_tokens,
                ):
                    if isinstance(event, TextDelta):
                        if first is None:
                            first = (time.perf_counter() - attempt.started) * 1000
                        emitted = True
                        yield event
                    elif isinstance(event, StreamDone):
                        attempts.append(self._record_ok(attempt, event.response, first))
                        yield RoutedDone(RoutedResponse(event.response, name, tuple(attempts)))
                        return
                msg = "stream ended without a final response"
                raise ProviderServerError(msg, provider=brain.provider, model=brain.model)
            except asyncio.CancelledError:
                # Stopped by the user (or the turn was cancelled): still an attempt on record.
                self._record_cancelled(attempt, first)
                raise
            except BrainError as exc:
                attempts.append(self._record_error(attempt, exc, first))
                wait = None
                if not emitted:  # never after text reached the user
                    wait = tries.again(exc.wait_s) if exc.passing else None
                    if wait is None and exc.fallback_eligible and others:
                        failed.append(exc)
                        name, tries, wait = others.pop(), Tries(try_for_s), 0.0
                if wait is None:
                    if name == plan.primary:
                        exc.attempts = tuple(attempts)
                        raise
                    raise AllBrainsFailedError(attempts, [*failed, exc]) from exc
                log.warning(
                    "brain.again",
                    extra={"from": attempt.brain, "to": name, "kind": exc.kind, "wait": wait},
                )
            await asyncio.sleep(wait)

    async def attach(self, name: str, messages: Sequence[Message]) -> list[Message]:
        """The prompt with every image filled in as brain ``name`` takes it (its own size)."""
        vision = self._config.vision_of(name)
        if vision is None:
            if looks(messages) is True:  # never sent without its image (ADR 0033)
                raise CantSeeImagesError(self._cant_see(name))
            return unseen(messages)
        if self.images is None:
            msg = "this router has no image store, so it cannot send images"
            raise RuntimeError(msg)
        return await self.images.attach(messages, vision)

    async def _check_budget(
        self,
        name: str,
        brain: BrainProvider,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec],
        max_output_tokens: int,
        budget: int,
    ) -> None:
        prompt = await brain.count_tokens(messages, tools=tools)
        if prompt + max_output_tokens > budget:
            raise PromptOverBudgetError(
                brain=name, prompt_tokens=prompt, max_output_tokens=max_output_tokens, budget=budget
            )

    def _record_ok(
        self, attempt: _Attempt, response: BrainResponse, first_token_ms: float | None
    ) -> CallRecord:
        usage = response.usage
        record = CallRecord(
            brain=attempt.brain,
            provider=self._config.brains[attempt.brain].provider_name,
            model=response.model,
            task=attempt.task,
            attempt=attempt.number,
            started_at=attempt.started_at,
            latency_ms=response.latency_ms,
            outcome="ok",
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cached_input_tokens=usage.cached_input_tokens,
            cache_write_input_tokens=usage.cache_write_input_tokens,
            cost_usd=(
                None
                if response.billing == "plan"
                else cost_usd(usage, self._config.brains[attempt.brain].pricing)
            ),
            fallback_from=attempt.fallback_from,
            billing=response.billing,
            api_cost_usd=(
                cost_usd(usage, self._config.brains[attempt.brain].pricing)
                if response.billing == "plan"
                else None
            ),
            first_token_ms=first_token_ms,
        )
        self._emit(record)
        return record

    def _record_error(
        self, attempt: _Attempt, exc: BrainError, first_token_ms: float | None
    ) -> CallRecord:
        record = CallRecord(
            brain=attempt.brain,
            provider=exc.provider,
            model=exc.model,
            task=attempt.task,
            attempt=attempt.number,
            started_at=attempt.started_at,
            latency_ms=(time.perf_counter() - attempt.started) * 1000,
            outcome=exc.kind,
            error=str(exc),
            fallback_from=attempt.fallback_from,
            billing=attempt.billing,
            first_token_ms=first_token_ms,
        )
        self._emit(record)
        return record

    def _record_cancelled(self, attempt: _Attempt, first_token_ms: float | None) -> CallRecord:
        cfg = self._config.brains[attempt.brain]
        record = CallRecord(
            brain=attempt.brain,
            provider=cfg.provider_name,
            model=cfg.model,
            task=attempt.task,
            attempt=attempt.number,
            started_at=attempt.started_at,
            latency_ms=(time.perf_counter() - attempt.started) * 1000,
            outcome="cancelled",
            fallback_from=attempt.fallback_from,
            billing=attempt.billing,
            first_token_ms=first_token_ms,
        )
        self._emit(record)
        return record

    def _emit(self, record: CallRecord) -> None:
        self.ledger.record(record)
        # The spec §1.4 log line: provider, model, tokens and latency, one per call (#48).
        log.info(
            "brain.call",
            extra={
                "brain": record.brain,
                "provider": record.provider,
                "model": record.model,
                "task": record.task,
                "attempt": record.attempt,
                "outcome": record.outcome,
                "billing": record.billing,
                "in": record.input_tokens,
                "out": record.output_tokens,
                "cached": record.cached_input_tokens,
                "ms": round(record.latency_ms),
                **(
                    {"ttft_ms": round(record.first_token_ms)}
                    if record.first_token_ms is not None
                    else {}
                ),
                "cost_usd": record.cost_usd,
                **({"fallback_from": record.fallback_from} if record.fallback_from else {}),
            },
        )


def _nothing_connected(config: BrainsConfig) -> str:
    # In catalog order (the defaults' providers come first), not alphabetical (#25).
    providers = list(dict.fromkeys(c.provider_name for c in config.brains.values()))
    keys = ", ".join(f"/login {p}" for p in providers)
    if "openai" not in providers:
        return f"no model account is connected. Connect one: {keys}"
    plan = "/login chatgpt (your ChatGPT plan)"
    return f"no model account is connected. Connect one: {plan}, or with an API key: {keys}"
