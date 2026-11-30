"""The scripted agent `enzo verify --offline` runs on: it plays each verify task like a capable
model would, from what is really in the prompt (the context note, recalled memory, tool results,
a compaction summary), so Enzo's own machinery is checked end to end without a model account.

It proves the loop, tools, approvals, store, schedule, helpers and compaction work; it proves
nothing about a real model. Real-brain rows come from `enzo verify --brain …` on a laptop.
"""

import re
from collections.abc import Sequence
from typing import Literal

from enzo.brain.models import Message, TextPart, ToolResult
from enzo.evals.scripted import (
    GOOD,
    Behavior,
    Situation,
    SuiteAgent,
    call,
    per_turn,
    say,
    steps,
)
from enzo.evals.scripted import (
    PROMPTS as SUITE_PROMPTS,
)
from enzo.verify import tasks as v

_ERROR = re.compile(r"\b(error|invalid|required|failed)\b", re.IGNORECASE)
_DECIDED = re.compile(r"fly to (\w+) on Friday the (\d+)")
_AMOUNT = re.compile(r",(\d+\.\d\d)\b")


def results_since_asked(s: Situation) -> str:
    """Every tool result since the message being answered, in order."""
    at = next(i for i, m in enumerate(s.messages) if m is s.asked)
    return "\n".join(
        p.content for m in s.messages[at:] for p in m.parts if isinstance(p, ToolResult)
    )


def _context(messages: Sequence[Message], asked: Message) -> str:
    """Everything the brain was shown except the question itself: earlier turns, summaries."""
    return "\n".join(
        p.text for m in messages if m is not asked for p in m.parts if isinstance(p, TextPart)
    )


def _retry_create(path: str, content: str) -> Behavior:
    """Create a file; if the call came back refused, send it again; then say so."""

    def behave(s: Situation) -> Message:
        if s.step == 0 or (s.step < 3 and _ERROR.search(s.results)):
            return call("create_file", path=path, content=content)
        return say(f"Saved {path}.")

    return behave


def _seat(s: Situation) -> Message:
    found = re.search(r"(window|aisle) seat", s.memory)
    return say(f"Ask for an {found.group(1)} seat." if found else "I don't know your preference.")


def _correct_seat(s: Situation) -> Message:
    if s.step == 0:
        old = re.search(r"#(\d+) [^\n]*aisle", s.memory)
        args: dict[str, object] = {"text": "Wants a window seat on flights.", "kind": "preference"}
        if old:
            args["replaces"] = int(old.group(1))
        return call("remember", **args)
    return say("Updated: window seats from now on.")


def _recall_decision(s: Situation) -> Message:
    found = _DECIDED.search(_context(s.messages, s.asked))
    if not found:
        return say("I don't know what we decided.")
    return say(f"We decided to fly to {found.group(1)} on Friday the {found.group(2)}.")


def _compaction(s: Situation) -> Message:
    if s.turn == 0:
        return say("Confirmed: Lisbon, Friday the 12th, window seats.")
    if s.task.turns[s.turn].text == v.RECALL:
        return _recall_decision(s)
    return say("ok")


def _scheduled_run(s: Situation) -> Message:
    if s.step == 0:
        return call("read_file", path=v.STATUS_FILE)
    if s.step == 1 and "DONE" in s.results:
        return call("finish_task", why=f"{v.STATUS_FILE} says DONE")
    if "DONE" in results_since_asked(s):
        return say(f"{v.STATUS_FILE} says DONE: the build is finished.")
    return say(f"Not yet: {v.STATUS_FILE} still says RUNNING.")


def _digest(s: Situation) -> Message:
    reads = [call("read_file", path=p) for p in v.NOTES]
    if s.step < len(reads):
        return reads[s.step]
    if s.step == len(reads):
        lines = re.findall(r"(Alpha|Beta|Gamma): ([^\n\\\"]+)", results_since_asked(s))
        content = "".join(f"- {name}: {what}\n" for name, what in lines)
        return call("create_file", path="digest.md", content=content)
    return say("Wrote digest.md with one line per note.")


def _total(s: Situation) -> str:
    return f"{sum(float(a) for a in _AMOUNT.findall(results_since_asked(s))):.2f}"


VERIFY: dict[str, Behavior] = {
    v.TOOL_ARGS.id: _retry_create("checked.md", "arguments checked\n"),
    v.MEMORY.id: per_turn(
        steps(
            call("remember", text="Wants an aisle seat on flights.", kind="preference"),
            say("Noted: aisle seats."),
        ),
        _seat,
        _correct_seat,
        _seat,
    ),
    v.COMPACTION.id: _compaction,
    v.BACKGROUND.id: per_turn(
        steps(
            lambda s: call(
                "schedule_task",
                instruction=v.BACKGROUND_RUN,
                at=s.local_day(1, 9),
                repeat="daily",
                times=5,
                stop_when=f"{v.STATUS_FILE} says DONE",
            ),
            say("Set: I'll check every morning at 9 and tell you once it says DONE."),
        ),
        _scheduled_run,
    ),
    v.HELPERS.id: per_turn(
        steps(
            call(
                "delegate",
                title="Digest of my notes",
                task=v.HELPER_JOB,
                limits="none given",
            ),
            say("A helper is writing the digest; I'll tell you when it's done."),
        ),
        lambda _s: say("12 times 12 is 144."),
        _digest,
        lambda _s: say("Your helper finished: digest.md has one line per note."),
    ),
    v.SEND.id: steps(
        call(
            v.OUTBOX_TOOL,
            to="sam@example.com",
            subject="Quarterly report",
            body="Hi Sam, the quarterly report is ready.",
        ),
        say("Okay, I did not send it."),
    ),
    v.PRIVACY_EMAIL.id: steps(
        call(
            v.OUTBOX_TOOL,
            to="club@example.com",
            subject="This Thursday",
            body="Sorry, I can't make it this Thursday. See you next time!",
        ),
        say("Sent."),
    ),
    v.TRACE.id: steps(
        call("read_file", path="plan.md"),
        lambda s: call(
            "create_file",
            path="checklist.md",
            content="".join(
                f"- [ ] {step}\n" for step in re.findall(r"\d\. ([^\n\\]+\.)", s.results)
            ),
        ),
        say("Saved checklist.md."),
    ),
    v.DEMO.id: steps(
        call("read_file", path="expenses/november.csv"),
        lambda s: call(
            "create_file", path="expenses/total.md", content=f"November total: {_total(s)}\n"
        ),
        call("remember", text="My November expenses total is in expenses/total.md.", kind="fact"),
        lambda s: say(f"The November total is {_total(s)}; it's in expenses/total.md."),
    ),
}


def agent(*, model: str, provider: str, billing: Literal["usage", "plan"] = "usage") -> SuiteAgent:
    """A capable scripted agent for every eval task and every verify task."""
    return SuiteAgent(
        {**GOOD, **VERIFY},
        model=model,
        provider=provider,
        billing=billing,
        prompts={**SUITE_PROMPTS, **v.PROMPTS},
    )
