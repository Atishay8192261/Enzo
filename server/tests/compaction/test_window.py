"""The context window inside the agent loop: count before every call, compact when over budget."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel, ConfigDict

from enzo.agent.loop import AgentEvent, TurnDone, TurnOutcome, run_turn
from enzo.brain.config import BrainConfig, BrainsConfig
from enzo.brain.errors import ProviderServerError
from enzo.brain.models import Message, NativePart, TextPart, ToolCall, ToolResult
from enzo.brain.provider import BrainProvider
from enzo.brain.router import Router
from enzo.brain.tokens import TokenCounter
from enzo.compaction import Compacted, ContextWindow
from enzo.compaction.view import split_lead
from enzo.tools import ToolRegistry, tool
from enzo.tools.focus import LOAD_TOOLS, in_toolbox
from enzo.tools.stored import OutputStore
from tests.agent import tools as t
from tests.compaction.fakes import Request, RuleBrain, config

SYSTEM = Message.system("You are Enzo.")


def brains(**kw: Any) -> dict[str, RuleBrain]:
    return {
        "main-1": RuleBrain("main", **kw.pop("main", {})),
        "quick-1": RuleBrain("quick", **kw.pop("quick", {})),
        "other-1": RuleBrain("other", provider="openai"),
    }


def make_router(
    cfg: BrainsConfig, fakes: dict[str, RuleBrain], available: Callable[[str], bool] | None = None
) -> Router:
    def build(c: BrainConfig) -> BrainProvider:
        return fakes[c.model]

    names = {c.model: n for n, c in cfg.brains.items()}
    return Router(
        cfg,
        build=build,
        available=lambda c: (available or (lambda n: n != "other"))(names[c.model]),
    )


def turn(n: int, words: str | None = None, *, size: int = 200) -> list[Message]:
    user = Message(
        role="user",
        parts=(TextPart(text=words or f"message {n} " + "x" * size), TextPart(text="[sent]")),
    )
    reply = Message(
        role="assistant",
        parts=(
            NativePart(provider="anthropic", payload={"thinking": f"old{n}"}),
            TextPart(text=f"reply {n} " + "y" * size),
        ),
    )
    return [user, reply]


def chat(turns: int, *, special: dict[int, str] | None = None) -> list[Message]:
    out = [SYSTEM]
    for n in range(1, turns + 1):
        out += turn(n, (special or {}).get(n))
    return out


async def run(
    history: list[Message],
    *,
    cfg: BrainsConfig | None = None,
    fakes: dict[str, RuleBrain] | None = None,
    registry: ToolRegistry | None = None,
    window: ContextWindow | None = None,
    **kw: Any,
) -> tuple[list[AgentEvent], TurnOutcome, ContextWindow, dict[str, RuleBrain]]:
    cfg = cfg or config()
    fakes = fakes or brains()
    router = make_router(cfg, fakes, kw.pop("available", None))
    window = window or ContextWindow(router, TokenCounter(cfg))
    events = [
        e
        async for e in run_turn(
            router,
            registry or ToolRegistry(),
            history,
            max_output_tokens=200,
            window=window,
            affinity="c1",
            **kw,
        )
    ]
    done = events[-1]
    assert isinstance(done, TurnDone)
    return events, done.outcome, window, fakes


def main_requests(fakes: dict[str, RuleBrain]) -> list[Request]:
    return [r for r in fakes["main-1"].requests if not r.summarizing]


async def test_a_short_chat_is_sent_as_it_is() -> None:
    history = [*chat(3), Message.user("hello")]
    events, out, window, fakes = await run(history)
    assert not any(isinstance(e, Compacted) for e in events)
    assert list(main_requests(fakes)[0].messages) == history
    assert fakes["quick-1"].requests == []
    assert window.made == []
    assert out.stop == "final_answer"


async def test_a_turn_over_the_trigger_is_summarized_first() -> None:
    """Spec §5.2: count before the call; over budget, older turns are summarized; the newest
    turns stay word for word; the transcript itself stays complete."""
    history = [*chat(24, special={2: "We decide to fly to Lisbon on Friday the 12th."})]
    history.append(Message.user("what did we decide?"))
    events, out, window, fakes = await run(history)

    compacted = [e for e in events if isinstance(e, Compacted)]
    assert len(compacted) == 1
    assert compacted[0].failed is None
    assert compacted[0].after < compacted[0].before
    # The conversation's own provider's fast brain wrote it (in as many calls as its small
    # window needed); the other provider never saw it.
    assert fakes["quick-1"].requests
    assert all(r.summarizing for r in fakes["quick-1"].requests)
    assert fakes["other-1"].requests == []
    sent = main_requests(fakes)[0].messages
    lead, rest = split_lead(sent)
    assert lead == [SYSTEM]
    summary = rest[0].text
    assert summary.startswith("[Summary of turns 1 to ")
    assert "We decide to fly to Lisbon on Friday the 12th." in summary  # turn 2's decision
    # Recent turns verbatim, without the replay data made before the summary existed.
    record = window.made[0]
    kept = rest[1:]
    assert kept[0].text.startswith(f"message {record.turns + 1} ")
    assert [m.text for m in kept if m.role == "assistant"] == [
        f"reply {n} " + "y" * 200 for n in range(record.turns + 1, 25)
    ]
    assert not any(m.native("anthropic") for m in kept)
    assert kept[-1] == history[-1]
    # Nothing was cut from what is saved.
    assert out.messages[: len(history)] == tuple(history)
    # The summary calls are on the turn's ledger, as "compact", on the fast brain.
    summaries = len(fakes["quick-1"].requests)
    assert [(c.brain, c.task) for c in out.brain_calls] == [
        *[("quick", "compact")] * summaries,
        ("main", "streaming"),
    ]


async def test_replay_data_made_after_a_summary_is_kept_on_later_calls() -> None:
    """Messages produced with the summary in the prompt keep their reasoning: it is valid."""
    history = [*chat(24), Message.user("next")]
    _, out, window, fakes = await run(history)
    later = [*out.messages, Message.user("and again")]
    _, _, _, fakes2 = await run(later, fakes=fakes, window=window)
    sent = main_requests(fakes2)[-1].messages
    assert sent[-2].native("anthropic") is not None  # the reply made after the summary
    assert all(m.native("anthropic") is None for m in sent[2:-3])  # older kept ones: stripped
    # The prompt is the earlier one plus the new messages: append-only, so caches stay warm.
    first = main_requests(fakes)[0].messages
    assert sent[: len(first)] == first


async def test_mid_turn_only_the_hard_limit_compacts() -> None:
    """A tool result may take the prompt past the trigger mid-turn without a summary (one cache
    reset per turn at most); only past the hard limit is it compacted mid-turn."""

    class Args(BaseModel):
        model_config = ConfigDict(extra="forbid")
        size: int

    class Out(BaseModel):
        text: str

    @tool(name="big", description="Return text.")
    async def big(args: Args) -> Out:
        return Out(text="z" * args.size)

    def calls(size: int) -> Message:
        return Message.assistant(
            tool_calls=(ToolCall(id=f"b{size}", name="big", arguments_json=f'{{"size": {size}}}'),)
        )

    history = [*chat(10), Message.user("fetch it")]  # ~730 tokens: under the trigger
    soft = 1_000 * 4  # pushes past compact_at (1,000) but stays under the limit (2,800)
    hard = 2_200 * 4
    for size, compacts in ((soft, False), (hard, True)):
        fakes = brains(main={"script": [calls(size)]})
        events, out, _, _ = await run(history, fakes=fakes, registry=ToolRegistry([big]))
        assert any(isinstance(e, Compacted) for e in events) is compacts, size
        assert out.stop == "final_answer"
        if compacts:  # the current tool round lost its replay data, nothing else changed
            sent = main_requests(fakes)[-1].messages
            assert sent[-1].role == "tool"
            assert sent[-2].native("anthropic") is None


async def test_a_failed_summary_falls_back_to_the_whole_chat_when_it_fits() -> None:
    history = [*chat(24), Message.user("next")]
    fakes = brains(
        quick={
            "summary_errors": [ProviderServerError("down", provider="anthropic", model="quick-1")]
        }
    )
    events, out, window, _ = await run(history, fakes=fakes)
    compacted = [e for e in events if isinstance(e, Compacted)]
    assert len(compacted) == 1
    assert compacted[0].failed == "the model could not be reached"
    assert list(main_requests(fakes)[0].messages) == history  # it fit, so it went whole
    assert window.made == []
    assert [c.outcome for c in out.brain_calls] == ["server_error", "ok"]  # both on record


async def test_a_summary_the_model_did_not_write_is_a_failure_not_a_guess() -> None:
    history = [*chat(24), Message.user("next")]
    fakes = brains(quick={"refuses_summary": True})
    events, _, window, _ = await run(history, fakes=fakes)
    assert [e.failed for e in events if isinstance(e, Compacted)] == [
        "the summary could not be written"
    ]
    assert window.made == []


async def test_a_summary_in_the_wrong_form_is_asked_for_again_with_what_was_wrong() -> None:
    fakes = brains(quick={"bad_summaries": ['{"story": "It', '{"notes": "all fine"}']})
    _, out, window, _ = await run([*chat(24), Message.user("next")], fakes=fakes)
    assert (out.stop, len(window.made)) == ("final_answer", 1)
    first, second, third = (r.messages[-1].text for r in fakes["quick-1"].requests[:3])
    assert "last try" not in first
    assert "last try" in second
    assert "notes" in third[len(first) :]  # it hears what was wrong


async def test_a_summary_with_objects_where_texts_belong_is_read() -> None:
    fact = {"text": "The lease ends on March 3, 2029.", "source": "turn 7", "date": None}
    told = json.dumps({"story": "A lease was read.", "facts": [fact, "Mia can't eat walnuts."]})
    fakes = brains(quick={"bad_summaries": [told]})
    _, _, window, _ = await run([*chat(24), Message.user("next")], fakes=fakes)
    facts = [f.text for f in window.made[0].summary.facts]
    assert facts[:2] == ["The lease ends on March 3, 2029. | turn 7", "Mia can't eat walnuts."]


async def test_with_no_summary_a_chat_too_long_goes_on_with_its_transcript_stored(
    tmp_path: Path,
) -> None:
    cfg, fakes = config(), brains(quick={"refuses_summary": True})
    store = OutputStore(
        tmp_path, tool_inline_chars=20_000, paste_inline_chars=100_000, excerpt_chars=4_000
    )
    router = make_router(cfg, fakes, None)
    window = ContextWindow(router, TokenCounter(cfg), store=store)
    special = {3: "Actually, make it 4 people, not 3."}
    history = [*chat(40, special=special), Message.user("next")]
    _, out, _, _ = await run(history, fakes=fakes, window=window)
    (made,) = window.made
    (kept,) = [r.id for r in made.summary.stored]
    assert special[3] in store.text(kept)
    assert out.stop == "final_answer"
    assert len(fakes["quick-1"].requests) == 3
    sent = "\n".join(m.text for m in main_requests(fakes)[0].messages)
    assert kept in sent
    assert special[3] in sent  # a correction is still carried word for word


async def test_nothing_oversized_is_ever_sent() -> None:
    """Spec §1.3.5: over the hard limit and unable to compact, the turn stops honestly."""
    huge = [*chat(40), Message.user("next")]
    fakes = brains(
        quick={
            "summary_errors": [ProviderServerError("down", provider="anthropic", model="quick-1")]
        }
    )
    _, out, _, _ = await run(huge, fakes=fakes)
    assert out.stop == "over_budget"
    assert "Nothing was sent" in out.text
    assert "about " in out.text
    assert main_requests(fakes) == []

    alone = [SYSTEM, Message.user("w" * 20_000)]  # nothing older to summarize
    fakes = brains()
    _, out, _, _ = await run(alone, fakes=fakes)
    assert out.stop == "over_budget"
    assert main_requests(fakes) == []
    assert fakes["quick-1"].requests == []


async def test_the_summary_stays_with_the_conversations_provider() -> None:
    """A provider without a fast brain summarizes with the conversation's own brain; another
    provider is never asked, even when it is connected and has one."""
    cfg = config()
    raw = cfg.model_dump()
    raw["brains"]["quick"]["api"] = "openai-responses"  # the only fast brain is elsewhere
    cfg = BrainsConfig.model_validate(raw)
    fakes = brains()
    history = [*chat(24), Message.user("next")]
    events, out, _, _ = await run(
        history, cfg=cfg, fakes=fakes, available=lambda n: True, override="main"
    )
    assert any(isinstance(e, Compacted) and e.failed is None for e in events)
    asked = [r.summarizing for r in fakes["main-1"].requests]
    assert asked[-1] is False
    assert all(asked[:-1])
    assert len(asked) > 1
    assert fakes["quick-1"].requests == []
    assert fakes["other-1"].requests == []
    assert out.brain_calls[0].brain == "main"
    assert out.brain_calls[0].task == "compact"


async def test_the_provider_counts_exactly_only_near_a_limit() -> None:
    fakes = brains(main={"exact": True})
    await run([*chat(2), Message.user("hi")], fakes=fakes)
    assert fakes["main-1"].counted == 0  # far from any limit: the local estimate only
    fakes = brains(main={"exact": True})
    await run([*chat(13), Message.user("hi")], fakes=fakes)  # ~950 of 1,000
    assert fakes["main-1"].counted >= 1


async def test_usage_reports_sharpen_the_next_estimate() -> None:
    """A brain whose prompts are really twice the estimate gets compacted earlier next time."""
    cfg = config()
    fakes = brains(main={"true_ratio": 2.0})
    router = make_router(cfg, fakes)
    counter = TokenCounter(cfg)
    history = [*chat(10), Message.user("one")]  # ~730 estimated: under the trigger
    first = ContextWindow(router, counter)
    events = [
        e
        async for e in run_turn(
            router, ToolRegistry(), history, window=first, max_output_tokens=200
        )
    ]
    assert not any(isinstance(e, Compacted) for e in events)
    done = events[-1]
    assert isinstance(done, TurnDone)
    second = ContextWindow(router, counter)
    again = [*done.outcome.messages, Message.user("two")]
    events = [
        e
        async for e in run_turn(router, ToolRegistry(), again, window=second, max_output_tokens=200)
    ]
    assert any(isinstance(e, Compacted) for e in events)  # 2x the estimate: over the trigger


async def test_big_instructions_alone_never_trigger_a_summary_per_turn() -> None:
    """Regression (live check): instructions and tool definitions bigger than the trigger made
    every turn "summarize" one tiny turn (a model call and a cache reset each time), and the
    first message said "couldn't summarize". Under the hard limit a summary must pay for itself."""
    rules = Message.system("Rules. " + "r" * 4_400)  # ~1,100 tokens: over the trigger alone
    fakes = brains()
    events, out, window, _ = await run([rules, Message.user("hi")], fakes=fakes)
    assert not any(isinstance(e, Compacted) for e in events)
    history = [*out.messages]
    for n in range(3):  # three short turns: too little older chat to be worth a summary
        events, out, window, _ = await run([*history, Message.user(f"more {n}")], fakes=fakes)
        history = [*out.messages]
        assert not any(isinstance(e, Compacted) for e in events)
        assert window.made == []
    assert fakes["quick-1"].requests == []
    assert out.stop == "final_answer"


async def test_a_summary_that_would_take_out_too_little_waits() -> None:
    """Over the trigger, but the older turns past the kept tail hold less than keep_recent: a
    summary would cost a call and a cache reset for almost nothing, so it waits."""
    rules = Message.system("Rules. " + "r" * 3_400)  # most of the trigger
    history = [rules, *turn(1, size=250), *turn(2, size=250), *turn(3, size=250)]
    events, _, window, fakes = await run([*history, Message.user("next")])
    assert not any(isinstance(e, Compacted) for e in events)
    assert window.made == []
    assert fakes["quick-1"].requests == []


async def test_a_smaller_fallback_does_not_make_the_chat_smaller() -> None:
    """It was compacted for a fallback that is hardly ever asked (changed by ADR 0136)."""
    raw = config().model_dump()
    raw["brains"]["other"]["context_window"] = 1_000  # it would compact above 600 tokens
    cfg = BrainsConfig.model_validate(raw)
    history = [*chat(10), Message.user("next")]  # ~730 tokens: under main's trigger (1,000)
    events, _, _, fakes = await run(
        history, cfg=cfg, available=lambda n: True, override="main", fakes=brains()
    )
    assert not any(isinstance(e, Compacted) for e in events)
    assert fakes["other-1"].requests == []


async def test_a_failed_summary_never_falls_back_to_another_provider() -> None:
    fakes = brains(
        quick={"summary_errors": [ProviderServerError("down", provider="anthropic", model="q")]}
    )
    history = [*chat(24), Message.user("next")]
    events, out, _, _ = await run(history, fakes=fakes, available=lambda n: True, override="main")
    assert [e.failed for e in events if isinstance(e, Compacted)] == [
        "the model could not be reached"
    ]
    assert fakes["other-1"].requests == []  # connected, same tier: still never asked
    assert [c.brain for c in out.brain_calls if c.task == "compact"] == ["quick"]


async def test_a_summary_that_would_lose_a_correction_is_never_used(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The invariants run on every summary: a lossy one fails loudly and the chat goes whole
    (it fits), instead of a summary without the user's correction."""
    import enzo.compaction.window as window_module  # noqa: PLC0415
    from enzo.compaction.summary import merge as real  # noqa: PLC0415

    def lossy(*args: Any) -> Any:
        return real(*args).model_copy(update={"corrections": ()})

    monkeypatch.setattr(window_module, "merge", lossy)
    history = [*chat(24, special={3: "Actually, make it 4 people, not 3."}), Message.user("next")]
    events, _, window, fakes = await run(history)
    assert [e.failed for e in events if isinstance(e, Compacted)] == [
        "the summary could not be written"
    ]
    assert window.made == []
    assert list(main_requests(fakes)[0].messages) == history


async def test_still_too_long_after_a_summary_stops_and_sends_nothing() -> None:
    history = [*chat(5), Message.user("w" * 12_000)]  # the new message alone is over the limit
    events, out, window, fakes = await run(history)
    assert [e.failed for e in events if isinstance(e, Compacted)] == [None]  # it did summarize
    assert len(window.made) == 1  # kept for the next turn
    assert out.stop == "over_budget"
    assert "even the newest messages alone are too long" in out.text
    assert main_requests(fakes) == []


async def test_toolboxes_a_summary_replaced_are_dropped_with_it() -> None:
    """ADR 0040: what a chat loaded stays offered while the load is in the prompt; once older
    turns are summarized (the prompt is rebuilt then anyway), loads in them are dropped."""
    registry = ToolRegistry([t.step, *in_toolbox("extra", [t.boom])])
    load = ToolCall(id="l1", name=LOAD_TOOLS, arguments_json='{"toolboxes": ["extra"]}')
    loaded = ToolResult(call_id="l1", name=LOAD_TOOLS, content='{"loaded": ["extra"]}')
    early = [Message.assistant(tool_calls=(load,)), Message.tool(loaded)]

    def with_load(turns: int) -> list[Message]:
        history = chat(turns)
        return [*history[:2], *early, *history[2:], Message.user("now?")]

    _, _, _, short = await run(with_load(3), registry=registry)
    assert [s.name for s in main_requests(short)[0].tools] == ["step", LOAD_TOOLS, "boom"]
    t.ran.clear()
    boom = ToolCall(id="b1", name="boom", arguments_json='{"value": "x"}')
    fakes = brains(main={"script": [Message.assistant(tool_calls=(boom,))]})
    events, out, _, long = await run(with_load(24), registry=registry, fakes=fakes)
    assert any(isinstance(e, Compacted) for e in events)
    assert [s.name for s in main_requests(long)[0].tools] == ["step", LOAD_TOOLS]
    assert t.ran == []  # no longer offered, so it never runs: the brain must load it again
    said = [p.content for m in out.messages for p in m.parts if isinstance(p, ToolResult)]
    assert any("not loaded yet" in r for r in said)
