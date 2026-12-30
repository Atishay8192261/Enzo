"""Auto picks by the job (ADR 0133): what each reply is routed as, read from the chat alone. The
models here are scripted: this proves the picking, not that the picks are good."""

import logging
from collections.abc import Sequence
from dataclasses import replace
from typing import Any, cast

import pytest
from pydantic import BaseModel, ConfigDict

from enzo.agent.auto import failing
from enzo.agent.loop import TurnOutcome, run_turn
from enzo.brain import (
    BadRequestError,
    BrainError,
    Message,
    ProviderServerError,
    ProviderTimeoutError,
    RateLimitError,
    ToolCall,
)
from enzo.brain.config import BrainConfig, load_config
from enzo.brain.fake import ScriptedBrain
from enzo.brain.models import TextDelta, ToolResult
from enzo.brain.router import Router
from enzo.tools import ToolRegistry, tool
from enzo.tools.focus import in_toolbox

CONFIG = load_config()
SOL, TERRA, ASTRA, LUNA = "gpt-6.2-sol", "gpt-6.1-terra", "gpt-6.2-astra", "gpt-6-luna"


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid")
    works: bool = True


class Out(BaseModel):
    ok: bool = True


async def _do(args: Args) -> Out:
    if not args.works:
        msg = "there is no window at that point"
        raise RuntimeError(msg)
    return Out()


def registry() -> ToolRegistry:
    def make(name: str, *, observes: str | None = None, **kw: Any) -> Any:
        return replace(tool(name=name, description=name, **kw)(_do), observes=observes)

    return ToolRegistry(
        [
            make("remember"),
            make("find", reads=True),
            *in_toolbox(
                "computer",
                [
                    make("click", acts=True, observes="screen"),
                    make("open_app", observes="screen"),
                    make("look", reads=True, observes="screen"),
                    make("send", requires_approval=True),
                ],
            ),
            *in_toolbox("github", [make("comment")]),
        ]
    )


_ids = iter(range(10**6))


def does(name: str, *, works: bool = True) -> Message:
    args = '{"works": false}' if not works else "{}"
    return Message.assistant(
        tool_calls=(ToolCall(id=f"t{next(_ids)}", name=name, arguments_json=args),)
    )


def loads(box: str) -> Message:
    args = f'{{"toolboxes": ["{box}"]}}'
    call = ToolCall(id=f"t{next(_ids)}", name="load_tools", arguments_json=args)
    return Message.assistant(tool_calls=(call,))


LOAD, MISS, HIT, LOOK = loads("computer"), "miss", "hit", "look"
SAID = Message.assistant("Done.")


def steps(*words: str) -> list[Message]:
    names = {MISS: ("click", False), HIT: ("click", True), LOOK: ("look", True)}
    return [does(names[w][0], works=names[w][1]) if w in names else does(w) for w in words]


class Models:
    """Every model of the shipped catalogue, reading one script in turn; ``asked`` lists who."""

    def __init__(
        self,
        script: Sequence[Message | BrainError],
        *,
        has: Sequence[str] = (SOL, TERRA, ASTRA, LUNA),
        refuses: Sequence[str] = (),
        error: type[BrainError] = BadRequestError,
    ) -> None:
        self._script = list(script)
        self.asked: list[str] = []
        self.router = Router(CONFIG, build=self._build, available=lambda c: c.model in has)
        self._refuses, self._error = refuses, error

    def _build(self, cfg: BrainConfig) -> Any:
        models = self

        class One(ScriptedBrain):
            async def chat(self, *args: Any, **kw: Any) -> Any:
                models.asked.append(cfg.model)
                if cfg.model in models._refuses:
                    msg = "this model is not available to your account"
                    raise models._error(msg, provider=cfg.provider_name, model=cfg.model)
                self._script.append(models._script.pop(0))
                return await super().chat(*args, **kw)

        return One([], provider=cfg.provider_name, model=cfg.model)

    async def turn(self, history: Sequence[Message], **kw: Any) -> tuple[TurnOutcome, str]:
        words, outcome = "", None
        async for event in run_turn(self.router, registry(), history, **kw):
            if isinstance(event, TextDelta):
                words += event.text
            outcome = getattr(event, "outcome", outcome)
        assert isinstance(outcome, TurnOutcome)
        return outcome, words


ASK = [Message.user("make a note in Notes")]


# -- the shipped settings ---------------


@pytest.mark.parametrize(
    ("task", "has", "expected"),
    [
        ("streaming", (SOL, TERRA, ASTRA, LUNA), SOL),
        ("computer", (SOL, TERRA, ASTRA, LUNA), TERRA),
        ("computer", (SOL, ASTRA, LUNA), SOL),  # an account without Terra
        ("computer", (LUNA,), LUNA),  # all it has
        ("hard", (SOL, TERRA, LUNA), SOL),  # an account without Astra: never the one it lacks
        ("computer", ("claude-haiku-5-5", "claude-sonnet-5-5"), "claude-sonnet-5-5"),
    ],
)  # fmt: skip
def test_each_task_goes_to_a_model_the_account_has(
    task: Any, has: tuple[str, ...], expected: str
) -> None:
    plan = Models([], has=has).router.plan(task)
    assert CONFIG.brains[plan.primary].model == expected


def test_a_tier_the_user_picked_is_their_providers_usual_one() -> None:
    plan = Models([]).router.plan("computer", override="balanced")
    assert CONFIG.brains[plan.primary].model == SOL


# -- the job ---------------


async def test_a_question_stays_where_it_is() -> None:
    models = Models([does("remember"), SAID])
    await models.turn([Message.user("whats 2 + 2")])
    assert models.asked == [SOL, SOL]


async def test_the_model_changes_when_the_job_shows_and_says_why(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    models = Models([LOAD, *steps(HIT), SAID])
    outcome, _ = await models.turn(ASK)
    assert models.asked == [SOL, TERRA, TERRA]
    assert [c.model for c in outcome.brain_calls] == models.asked
    (log,) = [r for r in caplog.records if r.getMessage() == "auto.task"]
    assert (cast("Any", log).task, cast("Any", log).why) == (
        "computer",
        "the job uses the computer toolbox",
    )


async def test_the_next_message_goes_on_with_the_same_model_until_the_job_changes() -> None:
    models = Models([LOAD, *steps(HIT), SAID, *steps(HIT), loads("github"), does("comment"), SAID])
    first, _ = await models.turn(ASK)
    models.asked.clear()
    again = [*first.messages, Message.user("now add milk to it")]
    await models.turn(again)
    # The same job, from its first word. Another toolbox is another job, though this one was used.
    assert models.asked == [TERRA] * 4
    models = Models([loads("github"), does("comment"), SAID])
    await models.turn([*first.messages, Message.user("comment on the pull request")])
    assert models.asked == [TERRA, SOL, SOL]


async def test_a_long_document_never_goes_down_to_the_jobs_model() -> None:
    models = Models([LOAD, *steps(HIT), SAID])
    await models.turn([Message.user("x" * 20_001)], task="hard")
    assert models.asked == [ASTRA] * 3


# -- trouble ---------------


async def test_a_job_whose_steps_keep_failing_moves_up_and_stays_up() -> None:
    # Looking again, looking something up and opening the app again between misses is still
    # trouble (#86).
    models = Models([LOAD, *steps(MISS, LOOK, MISS, "find", "open_app", MISS, HIT, MISS), SAID])
    await models.turn(ASK)
    assert models.asked == [SOL, *[TERRA] * 6, *[ASTRA] * 3]


async def test_a_step_that_works_ends_the_count() -> None:
    models = Models([LOAD, *steps(MISS, MISS, HIT, MISS, MISS, HIT), SAID])
    await models.turn(ASK)
    assert ASTRA not in models.asked


def told(kind: str) -> list[Message]:
    call = does("click").tool_calls[0]
    result = ToolResult(
        call_id=call.id, name="click", content=f'{{"error":"{kind}","message":"x"}}', is_error=True
    )
    return [Message.assistant(tool_calls=(call,)), Message.tool(result)]


def test_a_tool_that_is_not_there_counts_until_something_works() -> None:
    def called(name: str, error: str | None) -> list[Message]:
        call = ToolCall(id="c", name=name, arguments_json="{}")
        content = f'{{"error":"{error}","message":"x"}}' if error else "{}"
        result = ToolResult(call_id="c", name=name, content=content, is_error=error is not None)
        return [Message.assistant(tool_calls=(call,)), Message.tool(result)]

    missed = [*ASK, *called("find_mail", "unknown_tool"), *called("look", "invalid_arguments")]
    assert failing(registry(), missed) == 2
    assert failing(registry(), [*ASK, *called("look", "failed")]) == 0  # no model reads it better
    assert failing(registry(), [*missed, *called("look", None)]) == 0


@pytest.mark.parametrize(("kind", "counts"), [("failed", True), ("invalid_arguments", True),
    ("not_run", True), ("declined", False), ("stopped", False), ("unknown", False)])  # fmt: skip
def test_only_what_the_model_got_wrong_counts(kind: str, counts: bool) -> None:
    messages = [*ASK, *told(kind), *told(kind), *told(kind)]
    assert failing(registry(), messages) == (3 if counts else 0)


async def test_a_turn_that_waited_for_a_yes_goes_on_with_the_same_model() -> None:
    models = Models([LOAD, *steps(MISS, MISS, MISS), does("send")])
    outcome, _ = await models.turn(ASK)
    assert outcome.stop == "approval_pending"
    models = Models([SAID])
    yes = {outcome.pending[0].id: True}
    await models.turn(outcome.messages, decisions=yes, up=("gpt-astra", "gpt-terra"))
    assert models.asked == [ASTRA]


# -- a model that will not answer ---------------


async def test_a_model_the_account_may_not_use_is_left_for_the_one_before() -> None:
    models = Models([LOAD, *steps(HIT, HIT), SAID], refuses=(TERRA,))
    outcome, _ = await models.turn(ASK)
    assert outcome.stop == "final_answer"
    assert models.asked == [SOL, TERRA, SOL, SOL, SOL]  # tried once, not before every reply
    assert [c.outcome for c in outcome.brain_calls] == ["ok", "bad_request", "ok", "ok", "ok"]


#: Two companies connected; this chat is with the first.
CLAUDE = tuple(b.model for b in CONFIG.brains.values() if b.provider_name == "anthropic")
CHAT = next(
    c
    for c in (f"chat{i}" for i in range(99))
    if Router(CONFIG, available=lambda b: b.provider_name in ("openai", "anthropic"))
    ._providers(c)[0] == "openai"
)  # fmt: skip


async def test_moving_up_stays_with_the_company_that_has_the_chat() -> None:
    """The account has no Astra, and another company's strongest model is connected too."""
    script = [LOAD, *steps(MISS, MISS, MISS, HIT), SAID]
    models = Models(script, has=(SOL, TERRA, LUNA, *CLAUDE))
    await models.turn(ASK, affinity=CHAT)
    assert models.asked == [SOL, TERRA, TERRA, TERRA, SOL, SOL]


@pytest.mark.parametrize("error", [RateLimitError, ProviderServerError, ProviderTimeoutError])
@pytest.mark.parametrize(
    ("down", "script", "asked"),
    [
        (TERRA, [LOAD, *steps(HIT, HIT), SAID], [SOL, *[TERRA] * 3, SOL, SOL, SOL]),
        (
            ASTRA,
            [LOAD, *steps(MISS, MISS, MISS, HIT), SAID],
            [SOL, TERRA, TERRA, TERRA, *[ASTRA] * 3, TERRA, TERRA],
        ),
    ],
)
async def test_a_model_that_cannot_answer_now_is_left_for_the_one_before_not_another_companys(
    down: str, script: list[Message], asked: list[str], error: type[BrainError]
) -> None:
    has = (SOL, TERRA, ASTRA, LUNA, *CLAUDE)
    models = Models(script, has=has, refuses=(down,), error=error)
    outcome, _ = await models.turn(ASK, affinity=CHAT)
    assert outcome.stop == "final_answer"
    assert models.asked == asked


async def test_a_model_auto_did_not_choose_still_has_its_stand_in() -> None:
    """The usual route is as it was: at its limit, the other connected company answers."""
    models = Models([SAID], has=(SOL, LUNA, *CLAUDE), refuses=(SOL,), error=RateLimitError)
    outcome, _ = await models.turn(ASK, affinity=CHAT)
    assert outcome.stop == "final_answer"
    assert models.asked[:3] == [SOL] * 3
    assert models.asked[3] in CLAUDE


async def test_a_refused_message_is_still_the_users_to_hear_about() -> None:
    outcome, _ = await Models([], refuses=(SOL,)).turn(ASK)
    assert outcome.stop == "brain_failure"


# -- the user's own pick ---------------


async def test_a_model_the_user_picked_is_not_changed_only_the_job_goes_up(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    models = Models([LOAD, *steps(MISS, MISS, MISS, HIT, MISS, MISS, MISS), SAID])
    outcome, words = await models.turn(ASK, override="gpt-luna")
    assert models.asked == [*[LUNA] * 4, *[SOL] * 4, ASTRA]  # one at a time
    assert (outcome.stop, words) == ("final_answer", "Done.")  # nothing about it
    assert [r.getMessage() for r in caplog.records].count("step_up") == 2
    # The ledger names the one it stood in for, as it does for one that was down.
    assert {c.fallback_from for c in outcome.brain_calls[4:]} == {"gpt-luna"}


@pytest.mark.parametrize(
    ("override", "done", "has", "asked"),
    [
        ("gpt-luna", (MISS, MISS, HIT, MISS, MISS, HIT), (SOL, LUNA), {LUNA}),  # it managed
        ("gpt-astra", (MISS, MISS, MISS, MISS), (SOL, ASTRA), {ASTRA}),  # nothing is stronger
        ("gpt-luna", (MISS, MISS, MISS, MISS), (LUNA,), {LUNA}),  # nor on this account
        ("gpt-luna", (MISS, MISS, MISS, MISS), (LUNA, *CLAUDE), {LUNA}),  # another company is
    ],
)
async def test_the_job_stays_when_there_is_no_need_or_nobody(
    override: str, done: tuple[str, ...], has: tuple[str, ...], asked: set[str]
) -> None:
    models = Models([LOAD, *steps(*done), SAID], has=has)
    assert (await models.turn(ASK, override=override))[1] == "Done."
    assert set(models.asked) == asked


async def test_a_model_out_of_steps_or_words_leaves_the_job_to_the_next() -> None:
    models = Models([LOAD, *steps(*["open_app"] * 3), *steps("open_app"), SAID])
    outcome, _ = await models.turn(ASK, override="fast", max_steps=4)
    assert (outcome.stop, models.asked) == ("final_answer", [*[LUNA] * 4, SOL, SOL])
    models = Models([Message.assistant(" "), SAID])
    outcome, words = await models.turn(ASK, override="gpt-luna")
    assert (models.asked, words, len(outcome.messages)) == ([LUNA, SOL], "Done.", 2)
    models = Models([LOAD, *steps(*["open_app"] * 7), SAID], has=(LUNA, SOL))
    outcome, _ = await models.turn(ASK, override="fast", max_steps=4)
    # Each has its steps, once; then the last one answers from what there is.
    assert (outcome.stop, outcome.steps, len(models.asked)) == ("final_answer", 8, 9)


async def test_a_model_that_stops_after_a_failed_step_leaves_the_job_to_the_next() -> None:
    gave_up = Message.assistant("I could not.")
    models = Models([LOAD, *steps(MISS), gave_up, *steps(HIT), SAID])
    outcome, _ = await models.turn(ASK, override="gpt-luna")
    assert models.asked == [*[LUNA] * 3, SOL, SOL]
    assert outcome.text == "Done."
    assert "I could not." not in [m.text for m in outcome.messages]


async def test_a_model_in_trouble_leaves_the_job_to_a_stronger_one_of_its_company() -> None:
    models = Models([SAID], has=(LUNA, SOL), refuses=(LUNA,), error=ProviderServerError)
    outcome, _ = await models.turn(ASK, override="gpt-luna")
    assert outcome.stop == "final_answer"
    assert models.asked == [*[LUNA] * 3, SOL]
