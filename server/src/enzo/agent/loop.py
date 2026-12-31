"""The agent loop: call the brain, run the tools it asks for, feed results back, repeat (spec §4).

- Every call is validated before it runs; failures go back to the brain as data (§4.2).
- Independent calls from one reply run in parallel; dependent ones wait for the next step.
- Tools that need approval pause the turn until the user decides on the exact call (§12.3).
- The turn always ends with an explicit stop reason, never a silent loop (§4.2 stop conditions).
- The returned history ends in a consistent state, so an interrupted turn resumes where it stopped
  (§6.1): unanswered tool calls at the end are executed first on the next run.
"""

import asyncio
import json
import logging
from collections import Counter
from collections.abc import (
    AsyncIterator,
    Awaitable,
    Callable,
    Collection,
    Container,
    Mapping,
    Sequence,
)
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from functools import partial
from typing import Any, Literal, Protocol

from pydantic import BaseModel

from enzo.agent import auto, leaving
from enzo.agent.approvals import ApprovalRequest, approval_request
from enzo.agent.history import declined_before, failed_before, open_calls, unchanged, unknown_before
from enzo.agent.unfinished import Starting
from enzo.brain.config import TaskKind
from enzo.brain.errors import NO_ANSWER, BrainError
from enzo.brain.models import (
    BrainResponse,
    Message,
    TextDelta,
    TextPart,
    ToolCall,
    ToolSpec,
    looks,
)
from enzo.brain.router import (
    TRY_FOR_S,
    AllBrainsFailedError,
    CallRecord,
    PromptOverBudgetError,
    RoutedDone,
    Router,
)
from enzo.brain.toolcall import ValidatedCall
from enzo.compaction import Compacted, ContextOverflowError, ContextWindow, Fit
from enzo.context import brain_var, outside_var
from enzo.privacy.check import Verdict
from enzo.steer import last_turn
from enzo.tools.addresses import named_in_all
from enzo.tools.focus import focused, loaded_toolboxes, offered_specs, with_references
from enzo.tools.registry import (
    AFTER_CUT_OFF,
    AFTER_OUTSIDE_CONTENT,
    MAY_HAVE_HAPPENED,
    NEW_ADDRESS,
    NEW_TEXT,
    STEP_CAP,
    AlwaysAsks,
    Outgoing,
    Outside,
    SessionRule,
    Tool,
    ToolOutcome,
    ToolRegistry,
    in_background,
    plain_words,
    tried,
)
from enzo.tries import Outage, Tries

log = logging.getLogger(__name__)

DEFAULT_MAX_STEPS = 16
#: The most steps of a turn that works in an app or on a page: Enzo asks for one step per reply
#: there, since the screen changes after each. And of any other once no stronger model is left to
#: take the job over at ``DEFAULT_MAX_STEPS`` (ADR 0141).
SCREEN_STEPS = 40

type StopReason = Literal[
    "final_answer",
    "approval_pending",
    "max_steps",
    "refusal",
    "truncated",
    "brain_failure",
    "over_budget",
    "cancelled",
]


#: What the brain hears when the user says no to a card.
DECLINED = "The user declined this action. Do not retry it unasked."
#: What it hears when its reply reached the length limit in the middle of a call.
CUT_CALL = (
    "Not run: your reply reached its length limit before this call was whole. Make the call "
    "again, shorter or in parts."
)
ALREADY_DECLINED = (
    "Not asked again: the user already said no to this exact action in this turn. Do not ask "
    "again; tell the user what you could not do, or offer a different way."
)


class OutboundCheck(Protocol):
    """Looks for private details in what a call sends to a third party (spec §12.5, ADR 0029)."""

    async def check(self, outgoing: Sequence[Outgoing], history: Sequence[Message]) -> Verdict:
        """What the card must say, and whether a send that would not ask must ask first."""
        ...


@dataclass(frozen=True, slots=True)
class AiAway:
    """No AI answers: the turn goes on by itself, and asks again after ``seconds``."""

    seconds: float


@dataclass(frozen=True, slots=True)
class ToolStarted:
    call: ToolCall
    #: The step in plain words for the chat, e.g. "Reading plan.md" (#40).
    label: str


@dataclass(frozen=True, slots=True)
class ToolFinished:
    outcome: ToolOutcome
    label: str


@dataclass(frozen=True, slots=True)
class ApprovalNeeded:
    request: ApprovalRequest


@dataclass(frozen=True, slots=True)
class SessionApproved:
    """A call runs without a card: the user approved this kind of action for this session
    (ADR 0049). Yielded just before it runs, so its record is kept first."""

    request: ApprovalRequest


@dataclass(frozen=True, slots=True)
class TurnOutcome:
    stop: StopReason
    #: The final answer, or an honest report of why the turn stopped.
    text: str
    #: Full history including this turn: persist it, and pass it back to resume.
    messages: tuple[Message, ...]
    steps: int
    brain_calls: tuple[CallRecord, ...] = ()
    tool_outcomes: tuple[ToolOutcome, ...] = ()
    pending: tuple[ApprovalRequest, ...] = ()
    #: Why a brain_failure happened (e.g. "not_connected"), so each client can word it (#25).
    failure: str | None = None
    #: How long it waited for an AI to answer again (ADR 0139).
    waited_s: float = 0.0


@dataclass(frozen=True, slots=True)
class TurnDone:
    outcome: TurnOutcome


@dataclass(frozen=True, slots=True)
class Unsaid:
    """The words since the last step are not Enzo's answer: a stronger model goes on (ADR 0140)."""


@dataclass(frozen=True, slots=True)
class Progress:
    """A turn so far, after a step finished: what a checkpoint saves."""

    messages: tuple[Message, ...]
    brain_calls: tuple[CallRecord, ...]
    tool_outcomes: tuple[ToolOutcome, ...]


#: Called after each finished step (the brain's calls and their results are in the history).
type Checkpoint = Callable[[Progress], Awaitable[None]]


#: Awaited before a reply's calls run. If it raises, none of them runs.
type BeforeCalls = Callable[[Progress, Sequence[Starting]], Awaitable[None]]


#: Asked before each brain call after a step: what the user sent since the last one, as saved.
type Steer = Callable[[Progress], Awaitable[Sequence[Message]]]


#: Asked after a wait for an AI (ADR 0139): the turn so far as it reads now.
type Reread = Callable[[Progress], Awaitable[Sequence[Message]]]


#: ``Compacted``: older turns were summarized before a brain call (spec §5.2).
type AgentEvent = (
    TextDelta
    | Unsaid
    | AiAway
    | ToolStarted
    | ToolFinished
    | ApprovalNeeded
    | SessionApproved
    | Compacted
    | TurnDone
)


@dataclass
class _Turn:
    messages: list[Message]
    last: BrainResponse | None = None
    steps: int = 0
    brain_calls: list[CallRecord] = field(default_factory=list)
    tool_outcomes: list[ToolOutcome] = field(default_factory=list)
    #: What the last brain call was offered: its calls run only if offered (ADR 0040).
    offered: ToolRegistry | None = None
    #: What the last brain call was routed as; None before the first.
    task: TaskKind | None = None
    #: Tasks whose model refused to answer in this turn: Auto does not go back to them.
    refused: set[TaskKind] = field(default_factory=set)
    #: The last call only found that out: ask again.
    again: bool = False
    #: No stronger model is left, so this one goes on past the usual number of steps.
    longer: bool = False
    #: No steps are left either: the next reply answers from what there is.
    closing: bool = False
    #: How the turn waits while no AI answers (ADR 0139).
    away: Outage = field(default_factory=Outage)
    #: The words of a reply that broke off: the next call goes on from there (ADR 0139).
    begun: str = ""
    #: The tries of that reply, and how long the next one waits.
    tries: Tries | None = None
    wait_s: float = 0.0
    #: The brain that answered last, or was asked.
    brain: str | None = None
    #: The stronger brain the job went up to, the one it began with, and all that had it (ADR 0140).
    up: str | None = None
    job_of: str | None = None
    tried: set[str] = field(default_factory=set)
    #: The messages and steps there were then: only what came after counts for or against it.
    mark: int = 0
    spent: int = 0

    def goes_on(self) -> bool:
        """Whether a reply that broke off gets another try; the next call waits for it."""
        self.tries = self.tries or Tries(TRY_FOR_S)
        wait = self.tries.again()
        self.wait_s = wait or 0.0
        return wait is not None

    def reads(self, messages: Sequence[Message]) -> None:
        """The same turn, read again: the marks in it move with its length."""
        self.mark += len(messages) - len(self.messages)
        self.messages = list(messages)

    def went(self, up: tuple[str, str] | None) -> None:
        """The job is with a stronger model from here on: that one, and the one it began with."""
        if up is None:
            return
        self.up, self.job_of = up
        self.brain, self.mark, self.spent = self.up, len(self.messages), self.steps
        self.tried |= {*up}

    def progress(self) -> Progress:
        return Progress(tuple(self.messages), tuple(self.brain_calls), tuple(self.tool_outcomes))

    def done(
        self,
        stop: StopReason,
        text: str,
        pending: Sequence[ApprovalRequest] = (),
        *,
        failure: str | None = None,
    ) -> TurnDone:
        return TurnDone(
            TurnOutcome(
                stop=stop,
                text=text,
                messages=tuple(self.messages),
                steps=self.steps,
                brain_calls=tuple(self.brain_calls),
                tool_outcomes=tuple(self.tool_outcomes),
                pending=tuple(pending),
                failure=failure,
                waited_s=self.away.waited_s,
            )
        )


async def run_turn(  # noqa: PLR0912, PLR0913, PLR0915 - keyword-only turn settings
    router: Router,
    registry: ToolRegistry,
    history: Sequence[Message],
    *,
    task: TaskKind = "streaming",
    max_steps: int | None = None,
    max_output_tokens: int = 16_000,
    budget_tokens: int | None = None,
    decisions: Mapping[str, bool] | None = None,
    stop: asyncio.Event | None = None,
    override: str | None = None,
    affinity: str | None = None,
    window: ContextWindow | None = None,
    privacy: OutboundCheck | None = None,
    declined: Collection[str] = (),
    checkpoint: Checkpoint | None = None,
    before_calls: BeforeCalls | None = None,
    granted: Container[str] | None = (),
    steer: Steer | None = None,
    cards: bool = True,
    up: tuple[str, str] | None = None,
    patient: bool = False,
    reread: Reread | None = None,
) -> AsyncIterator[AgentEvent]:
    """Run one user turn. ``history`` already ends with the user's message (or a paused turn).

    The brain is offered the core tools and the toolboxes this chat loaded (spec §3 step 2,
    ADR 0040); a call to any other tool never runs.
    ``task`` is what the message asks for. With no model picked (``override``), Auto may route a
    later reply as another task, once the job or its trouble shows (ADR 0133);
    ``affinity`` (the conversation id) keeps the conversation with one provider (ADR 0010).
    ``window``: before every brain call the prompt is counted and, when over budget, older turns
    are summarized first (spec §1.3.5, §5.2). The returned history stays complete either way.
    ``privacy``: what a call sends out is checked for private details before it runs (ADR 0029).
    ``declined``: calls the user said no to; they never run, whatever their check says now.
    ``checkpoint``: awaited after each finished step, while the history is consistent (every call
    answered), so a turn saved there can be resumed from that step.
    ``before_calls``: awaited with the calls about to run, before the first of them starts.
    ``granted``: the kinds of action the user approved for this session in this chat (session
    rule keys, read live: a revoked one stops counting at once). A call of such a kind runs
    without a card; one that asks every time (risky, or carrying a private detail) never does.
    None disables both applying and offering session approvals for a script's turn.
    ``steer``: what the user sent while this turn ran joins it after the step that ran then,
    before the brain is asked what is next (ADR 0117).
    ``cards``: False for a helper the chat waits for: a call that needs the user's yes does not
    run, and the helper is told so (ADR 0134).
    ``up``: the turn waited or was cut off after its job went up to a stronger model: that one,
    and the one it began with (ADR 0140).
    ``patient``: when no AI answers, the turn waits until one does, up to a day (ADR 0139).
    ``reread``: after such a wait the turn goes on from what this gives, so what the user deleted
    meanwhile is not sent.
    """
    turn = _Turn(messages=list(history))
    turn.went(up)
    # Tools that show the brain an image are offered only to a brain that can see (ADR 0033).
    sees = router.can_see(task, override=override, affinity=affinity, vision=looks(history))
    ask = _Ask(
        router,
        registry,
        sees,
        task,
        max_output_tokens,
        budget_tokens,
        override,
        affinity,
        window,
        cards=cards,
        patient=patient,
        limited=max_steps is not None,
        reread=reread,
    )
    decided = decisions or {}
    # The calls the saved decisions answer: those this turn was waiting on when it resumed.
    # A call the brain makes later never runs on an old yes, even with the same id and content
    # (a brain whose call ids repeat): each decision answers its own call, once.
    waiting = {c.id for c in open_calls(turn.messages)}
    while True:
        turn.again = False
        unanswered = open_calls(turn.messages)
        if unanswered:
            # A resumed turn's calls were offered what its history had loaded then.
            offered = turn.offered or focused(registry, loaded_toolboxes(turn.messages))
            if leaves := leaving.asked(unanswered):  # Enzo's own call, no model's
                offered = leaving.REGISTRY
            outside = registry.read_outside_content(turn.messages)
            checks = (
                _gate(offered, c, privacy, turn.messages, declined, outside=outside)
                for c in unanswered
            )
            try:
                async with _stoppable(stop):
                    found = await asyncio.gather(*checks)
            except _StoppedError:
                never = (registry.not_executed(c, "not_run", NEVER_STARTED) for c in unanswered)
                turn.messages.append(Message.tool(*(o.result for o in never)))
                yield turn.done("cancelled", "Stopped at your request.")
                return
            gates = dict(zip((c.id for c in unanswered), found, strict=True))
            # The one place where a saved yes becomes a step that runs, right before it does. A yes
            # that no longer counts (too old by now) is left out here, and its card asks again.
            known = {
                g.request.id: decided[g.request.id]
                for call_id, g in gates.items()
                if g.request and call_id in waiting and g.request.id in decided
            }
            waiting = set()  # every call open now is answered below, so no decision counts twice
            asking = [g.request for g in gates.values() if g.request and g.request.id not in known]
            covered, pending = _approval_queue(asking, granted)
            if pending and not cards:
                gates, pending = _held_back(gates, pending), []
            if pending:
                for request in pending:
                    yield ApprovalNeeded(request)
                names = ", ".join(r.tool for r in pending)
                yield turn.done("approval_pending", f"Waiting for your approval: {names}.", pending)
                return
            for request in covered:
                yield SessionApproved(request)
            yes = {**known, **{r.id: True for r in covered}}
            keep = _Keep(before_calls, checkpoint)
            async for event in _execute(offered, unanswered, gates, yes, turn, stop, keep):
                yield event
                if isinstance(event, TurnDone):
                    return
            if leaves:
                _heard(ask, turn)
            continue
        if (
            halt := _halt(turn, stop, _step_limit(turn, registry, max_steps), registry)
        ) is not None:
            if _goes_on(ask, turn, halt):
                continue
            yield halt
            return
        if _stuck(ask, turn, router.config.routing.trouble.failed_steps):
            continue
        if steer is not None and turn.steps and not (turn.begun or turn.closing):
            turn.messages.extend(await steer(turn.progress()))
        async for event in _ask_brain(ask, turn, stop):
            yield event
            if isinstance(event, TurnDone):
                return
        finished = _judge_reply(turn, registry)
        if finished is not None:
            if not _goes_on(ask, turn, finished):
                yield finished
                return
            yield Unsaid()


def _held_back(
    gates: Mapping[str, "_Gate"], pending: Sequence[ApprovalRequest]
) -> dict[str, "_Gate"]:
    """No card can be shown: those that need one are refused, and the brain is told why."""
    held = {r.id for r in pending}
    return {
        call_id: replace(g, request=None, declined=NEEDS_A_YES, refused=True)
        if g.request and g.request.id in held
        else g
        for call_id, g in gates.items()
    }


def _approval_queue(
    asking: list[ApprovalRequest], granted: Container[str] | None
) -> tuple[list[ApprovalRequest], list[ApprovalRequest]]:
    if granted is None:
        return [], [
            replace(r, session=None, always="this request came from a script")
            if r.session is not None
            else r
            for r in asking
        ]
    covered = [r for r in asking if r.session is not None and r.session.key in granted]
    return covered, [r for r in asking if r not in covered]


def _step_limit(turn: _Turn, registry: ToolRegistry, max_steps: int | None) -> int:
    """More steps for a turn that works in an app or on a page, or that nobody else can finish; a
    limit set for it (a workflow step's) stays."""
    if max_steps is not None:
        return max_steps
    if turn.longer:
        return SCREEN_STEPS
    used = (registry.get(o.call.name) for o in turn.tool_outcomes)
    return SCREEN_STEPS if any(t and (t.acts or t.observes) for t in used) else DEFAULT_MAX_STEPS


@dataclass(frozen=True, slots=True)
class _Ask:
    router: Router
    registry: ToolRegistry
    #: The brain can see images: tools that show it one are offered (ADR 0033).
    sees: bool
    task: TaskKind
    max_output_tokens: int
    budget_tokens: int | None
    override: str | None
    affinity: str | None
    window: ContextWindow | None = None
    #: Auto changed the task: only the provider that has the chat may answer it, and when that
    #: model refuses, the turn goes on without it.
    provider: str | None = None
    #: The brain a stronger one does the job for (ADR 0140).
    instead_of: str | None = None
    #: False: nobody can be shown a card.
    cards: bool = True
    #: The turn waits out an outage.
    patient: bool = False
    reread: Reread | None = None
    #: How many steps it may take was set for it.
    limited: bool = False

    def auto(self, turn: _Turn) -> "_Ask":
        """How the next reply is routed, when the user left the model to Auto (ADR 0133)."""
        if turn.up is not None:
            sees = self.router.config.sees(turn.up)
            return replace(self, override=turn.up, sees=sees, instead_of=turn.job_of)
        if self.override is not None:
            return self
        ways = auto.wanted(self.router.config, self.registry, turn.messages, self.task)
        task, why = next((w for w in ways if w[0] not in turn.refused), ways[-1])
        moves = task != self.task or task == "reading"
        ask = self._moved(task, turn.messages) if moves else self
        was, turn.task = turn.task or self.task, ask.task
        if ask.task != was:
            log.info("auto.task", extra={"task": ask.task, "was": was, "why": why})
        return ask

    def _moved(self, task: TaskKind, messages: Sequence[Message]) -> "_Ask":
        """This reply routed as ``task`` by the provider that has the chat; as it was when that
        provider has no other model for it."""
        router, vision = self.router, looks(messages)
        try:
            base: TaskKind = "streaming" if self.task == "reading" else self.task
            now = router.plan(base, affinity=self.affinity, quiet=True, vision=vision).primary
            home = router.config.brains[now].provider_name
            new = router.plan(
                task, affinity=self.affinity, quiet=True, vision=vision, provider=home
            ).primary
        except BrainError:  # the call itself says why
            return self
        if new == now and self.task != "reading":
            return self
        return replace(self, task=task, sees=router.config.sees(new), provider=home)

    def offer(self, messages: Sequence[Message]) -> tuple[ToolRegistry, list[ToolSpec]]:
        """The tools offered with ``messages``: the core ones and the toolboxes they loaded."""
        view = focused(self.registry, loaded_toolboxes(messages))
        return view, offered_specs(self.registry, view, vision=self.sees)

    async def fit(self, messages: list[Message], specs: list[ToolSpec]) -> Fit:
        """Count first, and summarize older turns if over budget (spec §1.3.5, §5.2)."""
        if self.window is None:
            return Fit(messages)
        return await self.window.fit(
            messages,
            specs,
            task=self.task,
            override=self.override,
            affinity=self.affinity,
            reply=self.max_output_tokens,
            provider=self.provider,
        )


def _halt(
    turn: _Turn, stop: asyncio.Event | None, max_steps: int, registry: ToolRegistry
) -> TurnDone | None:
    if stop is not None and stop.is_set():
        _keep_partial(turn, ())
        return turn.done("cancelled", "Stopped at your request.")
    if turn.begun or turn.closing:  # no new step
        return None
    if turn.steps - turn.spent >= max_steps:
        return turn.done("max_steps", _max_steps_report(turn, registry))
    return None


async def _wait(ask: _Ask, turn: _Turn) -> None:
    """The wait before a new try. After one for an outage the turn is read again."""
    await asyncio.sleep(turn.wait_s)
    turn.wait_s = 0.0
    if turn.away.tries and ask.reread is not None:
        turn.reads(await ask.reread(turn.progress()))


async def _ask_brain(
    ask: _Ask, turn: _Turn, stop: asyncio.Event | None
) -> AsyncIterator[TextDelta | Compacted | AiAway | TurnDone]:
    """Stream one brain reply into the turn; a failure ends the turn with an honest report.

    What already streamed is never thrown away: a reply that breaks off goes on from there, and
    what the user saw stays in the conversation, also after Stop (#46, ADR 0139).
    """
    ask = ask.auto(turn)
    routed = None
    partial: list[str] = []
    sent: list[Message] = turn.messages
    try:
        async with _stoppable(stop):
            await _wait(ask, turn)
            _, everything = ask.offer(turn.messages)
            fit = await ask.fit(turn.messages, everything)
            turn.brain_calls.extend(fit.calls)
            if fit.compacted is not None:
                yield fit.compacted
            sent = fit.messages
            # Loads a summary replaced are dropped with it: the prompt is rebuilt then anyway.
            turn.offered, specs = ask.offer(sent)
            async for event in ask.router.stream(
                ask.task,
                with_references([*leaving.unseen(sent), *_notes(turn)]),
                tools=specs,
                tool_choice="none" if turn.closing else "auto",
                max_output_tokens=ask.max_output_tokens,
                override=ask.override,
                affinity=ask.affinity,
                budget_tokens=ask.budget_tokens,
                provider=ask.provider,
                fallback=fit.stands_in and turn.up is None,
                instead_of=ask.instead_of,
                try_for_s=0.0 if turn.away.tries else TRY_FOR_S,
            ):
                if isinstance(event, RoutedDone):
                    routed = event.routed
                else:
                    partial.append(event.text)
                    yield event
    except _StoppedError:
        _keep_partial(turn, partial)
        yield turn.done("cancelled", "Stopped at your request.")
        return
    except (PromptOverBudgetError, ContextOverflowError) as exc:
        _keep_partial(turn, partial)
        for stopped in _over_budget(turn, exc):
            yield stopped
        return
    except (BrainError, AllBrainsFailedError) as exc:
        if (news := _no_reply(ask, turn, exc, partial)) is not None:
            yield news
        return
    if routed is None:  # router.stream always ends in RoutedDone or raises; guard regardless
        yield turn.done("brain_failure", "I could not get an answer: no response.")
        return
    turn.steps += not turn.closing
    turn.away.tries = 0
    turn.brain_calls.extend(routed.attempts)
    turn.last = _whole(turn, routed.response)
    turn.messages.append(turn.last.message)
    turn.brain = routed.brain
    brain_var.set(routed.brain)  # the steps it asks for are its (an image's provenance)
    if ask.window is not None:  # the exact size of what was sent: sharper estimates next time
        ask.window.learn(routed.brain, sent, specs, routed.response.usage.input_tokens)


def _no_reply(
    ask: _Ask, turn: _Turn, exc: BrainError | AllBrainsFailedError, partial: Sequence[str]
) -> TurnDone | AiAway | None:
    """A call that ended without a whole reply. The turn goes on, unless this is a ``TurnDone``:
    from the words that came, with another model, or once an AI answers again (ADR 0139)."""
    attempts = [a for a in exc.attempts if isinstance(a, CallRecord)]
    turn.brain_calls.extend(attempts)
    turn.tried |= {a.brain for a in attempts}
    turn.brain = attempts[-1].brain if attempts else None
    told = ask.router.no_answer(exc)
    if not partial and _go_back(ask, turn, exc):
        return None
    its_own = exc.passing and bool(attempts) and attempts[-1].outcome in _ITS_OWN
    if (told or its_own) and not (turn.begun or partial) and step_up(ask, turn, exc.kind):
        return None
    if partial and exc.passing and turn.goes_on():
        log.warning("reply.goes_on", extra={"kind": exc.kind, "wait": turn.wait_s})
        turn.begun += "".join(partial)
        turn.again = True
        return None
    # A local AI waits for the user to start it, so they are told at once.
    if ask.patient and exc.passing and not told and (wait := turn.away.wait(exc.wait_s)):
        log.warning("ai.away", extra={"kind": exc.kind, "wait": wait, "so_far": turn.away.waited_s})
        turn.wait_s, turn.tries = wait, None
        turn.begun += "".join(partial)
        turn.again = True
        return AiAway(wait)
    if _keep_partial(turn, partial):
        text = f"The reply broke off ({_why(exc)}), and Enzo could not go on with it."
    else:
        text = told or f"I could not get an answer: {exc}"
    return turn.done("brain_failure", text, failure=exc.kind)


def _over_budget(
    turn: _Turn, exc: PromptOverBudgetError | ContextOverflowError
) -> list[Compacted | TurnDone]:
    """Nothing oversized is sent (spec §1.3.5): the turn stops with an honest report."""
    if isinstance(exc, PromptOverBudgetError):
        return [turn.done("over_budget", f"The conversation is too long for this task: {exc}.")]
    turn.brain_calls.extend(exc.calls)
    events: list[Compacted | TurnDone] = [exc.compacted] if exc.compacted else []
    return [*events, turn.done("over_budget", str(exc))]


class _StoppedError(Exception):
    """The user pressed Stop while the brain was answering."""


#: What a helper the chat waits for hears in place of a card.
NEEDS_A_YES = (
    "Not run: this needs the user's yes, which only the chat that asked you can get. Go on "
    "without it, and say in your report what you left out."
)
NO_STEPS_LEFT = "Not run: this message has no steps left."
#: What the brain hears for a step the user stopped while it ran.
NEVER_STARTED = "Not run: the user stopped Enzo before this step started."
STEP_STOPPED = "Stopped: the user stopped Enzo while this step ran; it did not finish."
ACTION_STOPPED = f"Stopped: the user stopped Enzo while this step ran. {MAY_HAVE_HAPPENED}"


@asynccontextmanager
async def _stoppable(stop: asyncio.Event | None) -> AsyncIterator[None]:
    """Run the body until it ends or ``stop`` is set; then cancel it where it waits.

    Built on ``asyncio.timeout``: the body keeps running in this task (an HTTP stream must be read
    and closed by the task that opened it), and Stop just makes the deadline expire now.
    """
    if stop is None:
        yield
        return
    try:
        async with asyncio.timeout(None) as deadline:
            watcher = asyncio.create_task(_expire_when_set(stop, deadline))
            try:
                yield
            finally:
                watcher.cancel()
    except TimeoutError:  # the expired deadline turns the cancellation into this, on exit
        if stop.is_set():
            raise _StoppedError from None
        raise


async def _expire_when_set(stop: asyncio.Event, deadline: asyncio.Timeout) -> None:
    await stop.wait()
    deadline.reschedule(asyncio.get_running_loop().time())


FROM_ENZO = "[From Enzo. The user did not write this and does not see it.]"
#: Sent when a turn is out of steps, for one call; the chat never holds it.
CLOSE = Message.user(
    f"{FROM_ENZO}\n"
    "No more steps can run for this message. Answer the user now from what you have: first what "
    "you did and found, then in one line what is still left, if anything. Say nothing about steps "
    "or limits, and do not say that you will go on."
)
#: Sent after the words of a reply that broke off, for one call; the chat never holds it.
GO_ON = Message.user(
    f"{FROM_ENZO}\n"
    "Your reply above broke off after its last character. Go on from exactly there, so that both "
    "read as one text: repeat nothing, and say nothing about the break."
)


def _notes(turn: _Turn) -> list[Message]:
    """What Enzo adds for this one call: that it is the last one, and where to go on."""
    notes = [CLOSE] if turn.closing else []
    return [*notes, Message.assistant(turn.begun), GO_ON] if turn.begun else notes


def _whole(turn: _Turn, response: BrainResponse) -> BrainResponse:
    """The reply with the words it began with before it broke off, as one message. The model's own
    record of it holds only the second part, so it is left out, as for a reply of another model."""
    if not turn.begun:
        return response
    words = TextPart(text=turn.begun + response.text)
    message = Message(role="assistant", parts=(words, *response.tool_calls))
    turn.begun = ""
    return response.model_copy(update={"message": message})


def _keep_partial(turn: _Turn, partial: Sequence[str]) -> bool:
    """Keep the words that already reached the user as an assistant message. True if any."""
    text = turn.begun + "".join(partial)
    turn.begun = ""
    if not text.strip():
        return False
    turn.messages.append(Message.assistant(text))
    return True


_GO_BACK = NO_ANSWER | {"bad_request", "auth"}
#: Trouble that may be this one model's: a stronger one of its company may still answer.
_ITS_OWN = {"rate_limit", "server_error"}


def _go_back(ask: _Ask, turn: _Turn, exc: BrainError | AllBrainsFailedError) -> bool:
    """Whether the model Auto moved to gave no answer (the account may not use it, a limit, an
    outage): the next call then goes to the one before it."""
    first = next((a.outcome for a in exc.attempts if isinstance(a, CallRecord)), None)
    if turn.up is not None and first in _GO_BACK:
        if not step_up(ask, turn, f"{turn.up} gave no answer: {first}"):
            turn.up = turn.brain = None  # the one before it goes on
        turn.again = True
        return True
    if ask.provider is None or first not in _GO_BACK or ask.task == "streaming":
        return False
    log.warning("auto.refused", extra={"task": ask.task, "kind": first})
    turn.refused.add(ask.task)
    turn.again = True
    return True


def step_up(ask: _Ask, turn: _Turn, why: str) -> bool:
    """Give the job to the next stronger model that this chat may go to (ADR 0140). It goes on
    from ``turn.messages`` as they stand, so take out first what it must not see. True: do not
    end the turn, the loop asks that model next, or first shows the one-time card for leaving a
    local AI. False: none is left. ``why``: for the log."""
    turn.mark = len(turn.messages)
    was = turn.brain or _planned(ask, turn)
    sent_now = looks(turn.messages) is True
    found = None
    if ask.task != "reading":  # the model that asked for the reading goes on from the report
        found = ask.router.next_up(was, ask.task, ask.affinity, tried=turn.tried, vision=sent_now)
    if found is None or (found[1] and not ask.cards):
        log.info("step_up.none", extra={"from": was, "why": why})
        return False
    turn.again = True
    name, asks = found
    log.info("step_up", extra={"from": was, "to": name, "why": why, "asks": asks})
    if asks:
        turn.messages.append(leaving.call())
        return True
    turn.tried |= {was} if was else set()
    turn.went((name, turn.job_of or was or "a local AI"))
    return True


def _planned(ask: _Ask, turn: _Turn) -> str | None:
    """The model that would answer now; None when none of this chat's can take the message."""
    if ask.override in ask.router.config.brains:
        return ask.override
    try:
        return ask.router.plan(
            ask.task,
            override=ask.override,
            affinity=ask.affinity,
            quiet=True,
            vision=looks(turn.messages),
        ).primary
    except BrainError:
        return None


def _stuck(ask: _Ask, turn: _Turn, enough: int) -> bool:
    """Whether the job went up now because its last steps failed, ``enough`` of them."""
    failed = auto.failing(ask.registry, turn.messages, turn.mark)
    return failed >= enough and step_up(ask, turn, f"{failed} steps in a row failed")


def _heard(ask: _Ask, turn: _Turn) -> None:
    """The user answered whether a company's AI may help: kept, and on a yes it goes on."""
    allowed = turn.tool_outcomes[-1].status == "ok"
    ask.router.companies.save(allowed=allowed)
    if allowed:
        step_up(ask, turn, "the user said yes")


def _goes_on(ask: _Ask, turn: _Turn, done: TurnDone) -> bool:
    """Whether the turn goes on where ``done`` would end it with the job not done: a stronger
    model, or else this one with more steps, and at last with its answer (ADR 0141)."""
    if turn.closing:
        return False
    if done.outcome.stop == "max_steps":
        if step_up(ask, turn, "out of steps"):
            return True
        turn.closing = turn.longer or ask.limited
        turn.longer = True
        log.info("steps.out", extra={"steps": turn.steps, "closing": turn.closing})
        return True
    if done.outcome.stop != "final_answer":
        return False
    closing = turn.messages.pop()  # the next one starts from the job, not from these words
    if done.outcome.text.strip():
        went = _stuck(ask, turn, 1)  # it stops though its last step failed
    else:
        went = step_up(ask, turn, "an empty reply")
    if not went:
        turn.messages.append(closing)
    return went


def _why(exc: BrainError | AllBrainsFailedError) -> str:
    return {
        "connection": "lost the connection to the model",
        "timeout": "the model stopped answering",
    }.get(exc.kind, str(exc))


def _judge_cut(turn: _Turn, registry: ToolRegistry, response: BrainResponse) -> TurnDone | None:
    """A reply that reached its length limit goes on, a few times at most (ADR 0139)."""
    if response.tool_calls:
        # A cut-off tool input can parse as a valid but wrong call: never run it. Answer each
        # call so the history stays consistent and a resume does not run it either.
        outcomes = [registry.not_executed(c, "not_run", CUT_CALL) for c in response.tool_calls]
        turn.messages.append(Message.tool(*(o.result for o in outcomes)))
        if turn.goes_on():
            return None
    elif response.text.strip() and turn.goes_on():
        turn.begun = turn.messages.pop().text
        return None
    return turn.done("truncated", response.text or "The reply was cut off (output limit).")


def _judge_reply(  # noqa: PLR0911 - one return for each way to end
    turn: _Turn, registry: ToolRegistry
) -> TurnDone | None:
    """Decide whether the reply ends the turn. ``None`` means: run its tool calls next."""
    if turn.again:
        return None
    response = turn.last
    if response is None:
        return turn.done("brain_failure", "I could not get an answer: no response.")
    if turn.closing and (response.tool_calls or not response.text.strip()):
        late = [registry.not_executed(c, "not_run", NO_STEPS_LEFT) for c in response.tool_calls]
        if late:
            turn.messages.append(Message.tool(*(o.result for o in late)))
        return turn.done("max_steps", _max_steps_report(turn, registry))
    if response.stop_reason == "refusal":
        return turn.done("refusal", response.text or "The model declined this request.")
    if response.stop_reason == "max_tokens":
        return _judge_cut(turn, registry, response)
    turn.tries = None
    if not response.tool_calls:
        return turn.done("final_answer", response.text)
    return None


@dataclass(frozen=True, slots=True)
class _Gate:
    """What a call needs before it runs, and the exact call that will run."""

    #: The approval to ask for; None when the tool needs none (or the call is invalid).
    request: ApprovalRequest | None
    #: The call to execute: the brain's call, or the prepared one the user approved.
    run: ToolCall
    #: Preparing the call failed: it does not run, and the brain is told why.
    error: str | None = None
    #: What the brain hears if the user says no (the card named private details).
    declined: str = DECLINED
    #: The user already said no to this call: it never runs.
    refused: bool = False
    #: This exact call already failed this turn and nothing has worked since: it is not run
    #: again, and the brain hears why (spec §14 "tool loop").
    repeat: str | None = None


async def _gate(
    registry: ToolRegistry,
    call: ToolCall,
    privacy: OutboundCheck | None = None,
    history: Sequence[Message] = (),
    declined: Collection[str] = (),
    *,
    outside: Outside = None,
) -> _Gate:
    """What a call needs before it runs. A call the user said no to never runs, whatever its
    check says now; the brain still hears why its card asked (the private details it named).
    A repeat of a call that just failed, or that the user said no to, is answered before
    anything is asked."""
    if _declined_again(registry, call, history):
        return _Gate(None, call, declined=ALREADY_DECLINED, refused=True)
    offered = registry.get(call.name) is not None
    if (failed := failed_before(call, history, offered=offered)) is not None:
        return _Gate(None, call, repeat=_repeat_note(failed))
    tool = registry.get(call.name)
    if tool and tool.reads and not tool.observes and unchanged(call, history):
        return _Gate(None, call, repeat=UNCHANGED)
    gate = await _ask_for(registry, call, privacy, history, outside=outside)
    if call.id not in declined:
        return gate
    return _Gate(None, gate.run, declined=gate.declined if gate.request else DECLINED, refused=True)


async def _ask_for(  # noqa: PLR0912, PLR0915 - one check after the other
    registry: ToolRegistry,
    call: ToolCall,
    privacy: OutboundCheck | None = None,
    history: Sequence[Message] = (),
    *,
    outside: Outside = None,
) -> _Gate:
    """The approval this exact call needs, if any. Invalid calls need none: they will not run.

    A tool with a ``prepare`` step is made exact first (e.g. a merge pinned to the PR's current
    head commit). The approval id covers the prepared arguments, so when the target has changed
    since the user was asked, the id differs and the user is asked again (§12.3). A tool that
    asks only sometimes (a browser step) says in its prepared call whether this one needs a yes.
    What the call sends out is checked for private details (ADR 0029): the card names them, and
    a send that would not ask (a search) asks first when it carries one. A write that asks after
    outside content (``outside``: what the chat read, ADR 0096, ADR 0104) always asks then,
    with no session rule. After content from the web, mail or an app, no session approval
    covers any call: a page could have asked for a step the user approved for other reasons.
    A step like one that was cut off, and may be done already, always asks too (ADR 0116).
    """
    tool = registry.get(call.name)
    outward = tool is not None and tool.outbound is not None and privacy is not None
    remote = outside == "remote"
    tainted = tool is not None and (
        (tool.asks_after_outside_content and outside is not None)
        or (tool.asks_after_remote_content and remote)
    )
    typed = tool is not None and tool.typed is not None and outside is not None
    wrote = typed or (
        tool is not None and (tool.address is not None or tool.asks_after_outside_content)
    )
    steps = registry.steps_taken(call, history) if tool and tool.acts and outside else 0
    capped = _so_many(steps)
    unknown = tool is not None and not tool.reads and unknown_before(call, history)
    session = None
    if tool is None or not (
        tool.requires_approval
        or tool.prepare
        or outward
        or tainted
        or wrote
        or _so_many(steps)
        or unknown
    ):
        return _Gate(None, call)
    checked = registry.validate(call)
    if not isinstance(checked, ValidatedCall):
        return _Gate(None, call)
    args, detail, summary = checked.args, None, None
    ask = tool.requires_approval or tainted or unknown
    sends: tuple[Outgoing, ...] = ()
    if tool.prepare is not None:
        try:
            prepared = await tried(
                partial(tool.prepare, args),
                name=call.name,
                timeout_s=tool.timeout_s,
                reads=True,  # it only looks up what the card shows
                tries=Tries(),
            )
        except Exception as exc:  # a lookup failed: nothing is asked and nothing runs
            return _Gate(None, call, error=f"{type(exc).__name__}: {exc}")
        args, detail, summary = prepared.args, prepared.detail, prepared.summary
        ask, sends, session = ask or prepared.ask, prepared.sends, prepared.session
        call = ToolCall(id=call.id, name=call.name, arguments_json=args.model_dump_json())
    own = _wrote_itself(registry, tool, args, history, outside) if wrote else None
    if wrote and tool.reads:
        steps = registry.links_followed(call, history)  # which ones it follows can spell, too
        if (instead := _instead(tool, history, own, steps)) is not None:
            return _Gate(None, call, repeat=instead)
        capped = _so_many(steps)
    own = own or capped
    ask = ask or own is not None
    verdict = Verdict()
    if privacy is not None and tool.outbound is not None:
        verdict = await privacy.check([*tool.outbound(args), *sends], history)
    forced = verdict.ask and not ask
    if not (ask or forced):
        return _Gate(None, call)  # runs as prepared, without asking
    if summary is None and (says := tool.summary or tool.activity):
        summary = says(args)
    if session is None and tool.session is not None:
        session = tool.session(args)
    rule = session if isinstance(session, SessionRule) else None
    always = session.reason if isinstance(session, AlwaysAsks) else tool.always_asks
    # A session's yes is not a yes to a second go of what may already have been done.
    again = "it may already have gone through"
    own = own or (again if registry.may_be_done(call.name, history) else None)
    if own is not None:  # or Enzo wrote it after outside content: only this yes counts
        rule, always = None, always or own
    if tainted or remote or unknown:  # text from outside may have asked for this, or it may be
        rule = None  # done already: only this yes counts
        always = AFTER_CUT_OFF if unknown else always or AFTER_OUTSIDE_CONTENT
    # What the privacy check flags always asks: a session approval never covers it (ADR 0049).
    if verdict.lines:
        rule, always = None, "it includes a private detail"
    request = approval_request(
        call,
        args,
        summary,
        detail,
        privacy=verdict.lines,
        session=rule,
        always=always,
        pin=tool.pin,
    )
    return _Gate(request, call, declined=_declined(verdict, forced=forced))


#: Told to the brain when work nobody watches would open an address it made up.
A_GUESS = (
    "Not run: this address is a guess. Nobody gave it, and no search or page you read shows it. "
    "Search for the page with web_search, or open an address from its results or from the links "
    "of a page you read, exactly as it stands there."
)
#: And when it only follows links, page after page.
ENOUGH_LINKS = (
    f"Not run: you have followed {STEP_CAP} links from page to page. Search with web_search for "
    "what is still missing, or finish with what you have."
)


def _so_many(steps: int) -> str | None:
    """Why the next of a long run of tiny steps asks: they could spell data out (decision 10)."""
    if steps == 0 or steps % STEP_CAP:
        return None
    return f"Enzo has taken {steps} steps in a row without asking you"


def _instead(
    tool: Tool[Any, Any], history: Sequence[Message], own: str | None, followed: int
) -> str | None:
    """What work nobody watches is told in place of a card for a page: the card would only stop
    it, and the page can wait. None: it opens, or it asks as usual."""
    if tool.requires_approval or not in_background(history):
        return None
    return A_GUESS if own else ENOUGH_LINKS if followed >= STEP_CAP else None


def _wrote_itself(
    registry: ToolRegistry,
    tool: Tool[Any, Any],
    args: BaseModel,
    history: Sequence[Message],
    outside: Outside,
) -> str | None:
    """Why the call asks because Enzo wrote part of it itself after outside content, here or in
    the chat its words came from, or None: an address no one else wrote (ADR 0104), or text
    typed into a page (decision 9)."""
    if tool.address is not None or tool.asks_after_outside_content:
        # What asks after outside content is kept for later chats: no other chat's words may
        # get an address in there unasked.
        found: str | Sequence[str] = named_in_all(args.model_dump(mode="json"))
        if tool.address is not None:
            found = tool.address(args)
        addresses = (found,) if isinstance(found, str) else found
        if any(registry.made_up(a, history, outside) for a in addresses):
            return NEW_ADDRESS
    if tool.typed is None or outside is None:
        return None
    return NEW_TEXT if registry.new_text(tool.typed(args), history) else None


def _declined_again(registry: ToolRegistry, call: ToolCall, history: Sequence[Message]) -> bool:
    """The user said no to this action in this turn. Compared by validated arguments, so ``5``
    and ``5.0`` are one action. A tool that prepares its call is left out: the same arguments
    can do something else by now (the same button places a changed order), so it asks again."""
    tool = registry.get(call.name)
    if tool is None or tool.prepare is not None:
        return False
    key = _action(registry, call)
    return declined_before(call, history, lambda earlier: _action(registry, earlier) == key)


def _action(registry: ToolRegistry, call: ToolCall) -> str:
    checked = registry.validate(call)
    if isinstance(checked, ValidatedCall):
        # Sorted: a connector's tool keeps fields in the order the brain sent them.
        return f"{call.name}:{json.dumps(checked.args.model_dump(mode='json'), sort_keys=True)}"
    return f"{call.name}:{call.arguments_json}"


#: What the brain hears when it looks a third time in a row at what does not change.
UNCHANGED = (
    "Not run: this exact call gave the same result twice in a row just now. Use that result, do "
    "something else, or answer."
)


def _repeat_note(failed: str) -> str:
    return (
        f"Not run: this exact call already failed in this turn ({plain_words(failed, 300)}) and "
        "nothing has worked since. Do not repeat it: change the arguments, try another tool, "
        "or tell the user what failed."
    )


def _declined(verdict: Verdict, *, forced: bool) -> str:
    """What the brain hears after a no to a card that named private details (§12.5)."""
    if not verdict.lines:
        return DECLINED
    what = " and ".join(verdict.kinds) or "private details"
    if forced:
        return (
            f"The user did not want this sent with {what}. Do it again without those details, "
            "or tell the user what you could not do."
        )
    return (
        f"The user declined. The card said it includes {what}: offer to do it without those "
        "details. Do not do it again unasked."
    )


async def _execute(
    registry: ToolRegistry,
    calls: Sequence[ToolCall],
    gates: Mapping[str, _Gate],
    decided: Mapping[str, bool],
    turn: _Turn,
    stop: asyncio.Event | None = None,
    keep: "_Keep | None" = None,
) -> AsyncIterator[AgentEvent]:
    runnable: list[ToolCall] = []
    approved: set[str] = set()  # the user said yes to these calls' own cards
    declined: dict[str, ToolOutcome] = {}
    for call in calls:
        gate = gates[call.id]
        if gate.refused or (gate.request is not None and not decided[gate.request.id]):
            declined[call.id] = registry.not_executed(call, "declined", gate.declined)
            continue
        if gate.repeat is not None:
            declined[call.id] = registry.not_executed(call, "not_run", gate.repeat)
            continue
        if gate.error is not None:
            declined[call.id] = registry.not_executed(
                call, "failed", f"Could not check this action, so it was not run: {gate.error}"
            )
            continue
        runnable.append(gate.run)
        if gate.request is not None:
            approved.add(gate.run.id)
    # A call to a tool that was not offered is refused before it runs, and the brain loads its
    # toolbox: plumbing, not a step the user needs to see fail (ADR 0040). It is still recorded.
    unseen = {c.id for c in runnable if registry.not_offered(c.name)}
    keep = keep or _Keep()
    if keep.before is not None and (starting := _starting(registry, runnable, gates)):
        await keep.before(turn.progress(), starting)
    for call in runnable:
        if call.id not in unseen:
            yield ToolStarted(call, registry.activity(call))
    done, stopped = await _run(registry, runnable, approved, turn, stop)
    ran = {o.call.id: o for o in done}
    outcomes = [
        replace(o, label=registry.activity(o.call))
        for o in (ran.get(c.id) or declined[c.id] for c in calls)
    ]
    turn.tool_outcomes.extend(outcomes)
    turn.messages.append(Message.tool(*(o.result for o in outcomes)))
    if keep.after is not None and not stopped:  # what ran is saved before anyone hears of it
        await keep.after(turn.progress())
    for outcome in outcomes:
        # What ran and how it went; never its arguments or result, which may be private (#48).
        log.info(
            "tool.call",
            extra={
                "tool": outcome.call.name,
                "call": outcome.call.id,
                "status": outcome.status,
                "ms": round(outcome.latency_ms),
            },
        )
        if outcome.call.id not in unseen:
            yield ToolFinished(outcome, outcome.label or registry.activity(outcome.call))
    if stopped:
        yield turn.done("cancelled", "Stopped at your request.")


@dataclass(frozen=True, slots=True)
class _Keep:
    """What saves a step: before its calls run, and once they are answered."""

    before: BeforeCalls | None = None
    after: Checkpoint | None = None


def _starting(
    registry: ToolRegistry, runnable: Sequence[ToolCall], gates: Mapping[str, _Gate]
) -> list[Starting]:
    found: dict[str, Starting] = {}
    for call in runnable:
        request = gates[call.id].request
        words = (request.summary if request else None) or registry.activity(call)
        tool = registry.get(call.name)
        if request is not None and tool is not None and tool.schema is not None:
            # A connector's card says "Mail: Send email" and lists the rest: name it here too.
            shown = request.arguments if request.shown is None else request.shown
            words += "".join(f", {k}: {plain_words(str(v), 60)}" for k, v in shown.items() if v)
        approval = request.id if request else None
        reads = _reads(registry, call)
        found[call.id] = Starting(call.id, plain_words(words, 300), approval, reads)
    return list(found.values())


def _reads(registry: ToolRegistry, call: ToolCall) -> bool:
    """Doing it again changes nothing: it only reads, or no such tool runs here."""
    tool = registry.get(call.name)
    return tool is None or tool.reads


async def _run(
    registry: ToolRegistry,
    runnable: list[ToolCall],
    approved: set[str],
    turn: _Turn,
    stop: asyncio.Event | None,
) -> tuple[list[ToolOutcome], bool]:
    """The calls' outcomes, and whether the user stopped them."""
    if stop is not None and stop.is_set():  # nothing starts after a Stop, whatever was approved
        return [registry.not_executed(c, "not_run", NEVER_STARTED) for c in runnable], True
    # Work these calls hand on (a helper's brief) carries the chat's mark (ADR 0104).
    finished: dict[str, ToolOutcome] = {}
    marked = outside_var.set(registry.read_outside_content(turn.messages))
    try:
        # Stop ends a running step too (a test suite, a build): it is cancelled where it waits,
        # so a command's whole process group is killed, and it is answered as stopped.
        async with _stoppable(stop):
            return await registry.execute_all(runnable, approved, finished), False
    except _StoppedError:
        cut = {
            c.id: registry.not_executed(
                c, "stopped", STEP_STOPPED if _reads(registry, c) else ACTION_STOPPED
            )
            for c in runnable
        }
        return list({**cut, **finished}.values()), True
    finally:
        outside_var.reset(marked)


#: How a step that did not work out is named in the report.
_NOT_OK = {
    "invalid_arguments": "rejected",
    "unknown_tool": "rejected",
    "failed": "failed",
    "bad_result": "failed",
    "timeout": "timed out",
    "declined": "declined",
    "not_run": "not run",
    "unknown": "not known",
}


def _max_steps_report(turn: _Turn, registry: ToolRegistry) -> str:
    """What was tried and what is still open, for the user: steps in plain words, never tool
    names (§10.3), and the request in their own words, without the context note or the memory
    that rode with it (ADR 0007)."""
    tried = Counter((registry.activity(o.call), _NOT_OK.get(o.status)) for o in turn.tool_outcomes)
    steps = [_tried(label, problem, n) for (label, problem), n in tried.items()]
    summary = ", ".join(steps) or "no steps"
    start = last_turn(turn.messages, -1)
    words = turn.messages[start].parts[0] if start >= 0 else None
    request = words.text if isinstance(words, TextPart) else ""
    return (
        f"Stopped after {turn.steps} steps without a final answer. "
        f"Tried: {summary}. Still open: {plain_words(request, 200)}"
    )


def _tried(label: str, problem: str | None, n: int) -> str:
    notes = [problem] if problem else []
    if n > 1:
        notes.append(f"{n} times")
    return f"{label} ({', '.join(notes)})" if notes else label
