"""Whether Enzo gets a job done over a connection that fails, with a real AI (ADR 0139):

    cd server && uv run python -m tests.tries.check --brain gpt-luna
    ENZO_BRAINS_CONFIG=local.toml uv run python -m tests.tries.check --brain <its name there>
    ... --dry-run                                                       no AI: the rig only

The AI, Enzo's loop and its connector are real. The notes service is a small one on this computer,
and the failures are made on the way, to it or to the AI: no Wi-Fi to switch off, nothing of
yours is touched.
About 2 AI calls a case, and 21 for the one of 20 steps.
Exit 0: all passed. 1: one failed. 3: the AI did not answer.
"""

import argparse
import asyncio
import os
import re
import sys
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx2
from pydantic import BaseModel, ConfigDict

from enzo import logs
from enzo.accounts.chatgpt import host_id
from enzo.agent.approvals import ApprovalRequest
from enzo.agent.loop import TurnDone, TurnOutcome, run_turn
from enzo.brain.config import BrainConfig, load_config
from enzo.brain.errors import ProviderConnectionError
from enzo.brain.factory import build_brain, has_key
from enzo.brain.fake import ScriptedBrain
from enzo.brain.models import (
    Capabilities,
    Message,
    StreamEvent,
    TextDelta,
    ToolCall,
    ToolChoice,
    ToolSpec,
)
from enzo.brain.provider import BrainProvider
from enzo.brain.router import Router
from enzo.config import Settings
from enzo.evals.command import choose
from enzo.evals.harness import pinned
from enzo.gateway.connections import build_accounts
from enzo.tools import ToolRegistry, tool
from tests.connectors.test_lost_answer import LOST, drops, notes


@dataclass(frozen=True, slots=True)
class Case:
    name: str
    #: What the dry run's AI says.
    script: tuple[Message, ...]
    #: Runs it; what went wrong, or None.
    run: Callable[[Router], Awaitable[str | None]]


class NoAnswerError(Exception):
    """The AI gave no answer, so the case says nothing about Enzo."""


async def turn(
    router: Router,
    tools: ToolRegistry,
    ask: str,
    cards: list[ApprovalRequest] | None = None,
    **settings: Any,
) -> TurnOutcome:
    """One turn, with a yes to every card. ``cards`` collects them."""
    history = [Message.user(ask)]
    decisions: dict[str, bool] = {}
    while True:
        async for event in run_turn(router, tools, history, decisions=decisions, **settings):
            if isinstance(event, TurnDone):
                out = event.outcome
        if out.stop == "brain_failure":
            raise NoAnswerError(out.text)
        if out.stop != "approval_pending":
            return out
        history = list(out.messages)
        decisions |= {r.id: True for r in out.pending}
        if cards is not None:
            cards.extend(out.pending)


async def a_read_that_fails_twice(router: Router) -> str | None:
    async with notes(LOST["wifi gone"], arrives=True, times=2) as (tools, state):
        out = await turn(router, tools, "Search my notes for pasta. What do I have to buy?")
    if len(state.searched) < 3:
        return f"the notes were asked {len(state.searched)} times, not 3"
    return None if "basil" in out.text.lower() else f"no answer from the notes: {out.text[:200]}"


async def a_change_that_never_left(router: Router) -> str | None:
    async with notes(drops(httpx2.ConnectError), arrives=False, times=2, on=b"") as (tools, state):
        await turn(router, tools, "Add a note with the title Rent and the text: Pay it Friday.")
    return None if len(state.added) == 1 else f"the note was added {len(state.added)} times"


async def a_change_that_may_have_gone_out(router: Router) -> str | None:
    async with notes(LOST["wifi gone"], arrives=True, times=1) as (tools, state):
        cards: list[ApprovalRequest] = []
        await turn(router, tools, "Add a note with the title Rent and the text: Pay it.", cards)
    # The AI may ask to add it again, on a card of its own: Enzo itself sends nothing twice.
    if 1 <= len(state.added) <= len(cards):
        return None
    return f"the note was added {len(state.added)} times, on {len(cards)} cards"


class Breaks(ScriptedBrain):
    """The real AI over a line that breaks: ``times`` calls fail, each after ``words`` pieces."""

    def __init__(self, real: BrainProvider, times: int, words: int) -> None:
        super().__init__([], provider=real.provider, model=real.model)
        self.real, self.times, self.words = real, times, words

    @property
    def capabilities(self) -> Capabilities:
        return self.real.capabilities

    async def stream(
        self,
        messages: Sequence[Message],
        *,
        tools: Sequence[ToolSpec] = (),
        tool_choice: ToolChoice = "auto",
        max_output_tokens: int,
    ) -> AsyncIterator[StreamEvent]:
        breaks, came = self.times > 0, 0
        self.times -= 1
        gone = ProviderConnectionError("the line broke", provider=self.provider, model=self.model)
        if breaks and not self.words:
            raise gone
        async for event in self.real.stream(
            messages, tools=tools, tool_choice=tool_choice, max_output_tokens=max_output_tokens
        ):
            yield event
            came += isinstance(event, TextDelta)
            if breaks and came == self.words:
                raise gone


def breaking(router: Router, times: int, words: int) -> Router:
    return Router(
        router.config,
        build=lambda c: Breaks(router._build(c), times, words),
        available=router._available,
    )


async def a_call_that_fails_twice(router: Router) -> str | None:
    out = await turn(breaking(router, 2, 0), ToolRegistry([]), "What is 2 + 3? Only the number.")
    return None if "5" in out.text else f"no answer: {out.text[:200]}"


async def an_ai_that_is_gone_for_a_while(router: Router) -> str | None:
    """Three quick tries fail, so Enzo waits (30 s) and asks again by itself."""
    ask = "What is 2 + 3? Only the number."
    out = await turn(breaking(router, 3, 0), ToolRegistry([]), ask, patient=True)
    if not out.waited_s:
        return "it did not wait, so nothing was tested"
    return None if "5" in out.text else f"no answer: {out.text[:200]}"


async def a_reply_that_breaks_off(router: Router) -> str | None:
    """Twenty numbers, broken off after a few: each must be there once, in order."""
    ask = "Write the numbers from 1 to 20 in digits on one line, with commas. Nothing else."
    out = await turn(breaking(router, 1, 6), ToolRegistry([]), ask)
    if [c.outcome for c in out.brain_calls] != ["connection", "ok"]:
        return "the reply came in one piece, so nothing was tested"
    counted = [int(n) for n in re.findall(r"\d+", out.text)]
    return None if counted == [*range(1, 21)] else f"it does not read as one text: {out.text!r}"


class Code(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str


class Page(BaseModel):
    says: str


#: Pages that can only be read one after the other: each names the code of the next.
CODES = [f"{n * 7919 % 9973:04d}" for n in range(1, 21)]
FOLLOW = f"Open page {CODES[0]}, then go on page by page to the last one. Which word is on it?"


@tool(name="open_page", description="Opens the page with this code.", reads=True)
async def open_page(args: Code) -> Page:
    if args.code not in CODES:
        return Page(says="There is no such page.")
    after = CODES[CODES.index(args.code) + 1 :]
    if not after:
        return Page(says="This is the last page. The word is WILLOW.")
    return Page(says=f"The next page has the code {after[0]}.")


async def a_job_of_twenty_steps(router: Router) -> str | None:
    out = await turn(router, ToolRegistry([open_page]), FOLLOW)
    right = out.stop == "final_answer" and "willow" in out.text.lower()
    return None if right else f"{out.steps} steps, {out.stop}: {out.text[:200]}"


async def a_job_that_runs_out_of_steps(router: Router) -> str | None:
    """It ends with an answer of the AI's own, which gives no word: it never read one."""
    out = await turn(router, ToolRegistry([open_page]), FOLLOW, max_steps=3)
    right = out.stop == "final_answer" and "willow" not in out.text.lower()
    return None if right else f"{out.steps} steps, {out.stop}: {out.text[:200]}"


def says(tool: str, arguments: str, then: str) -> tuple[Message, ...]:
    return (
        Message.assistant(tool_calls=(ToolCall(id="c1", name=tool, arguments_json=arguments),)),
        Message.assistant(then),
    )


def pages(count: int) -> list[Message]:
    calls = (ToolCall(id=c, name="open_page", arguments_json=f'{{"code":"{c}"}}') for c in CODES)
    return [Message.assistant(tool_calls=(c,)) for c in calls][:count]


COUNTED = " " + ", ".join(str(n) for n in range(7, 21))
CASES = (
    Case(
        "a read that fails twice",
        says("notes_search_notes", '{"query":"pasta"}', "Buy basil."),
        a_read_that_fails_twice,
    ),
    Case(
        "a change that never left",
        says("notes_add_note", '{"title":"Rent","body":"Pay it Friday."}', "Added."),
        a_change_that_never_left,
    ),
    Case(
        "a change that may have gone out",
        says("notes_add_note", '{"title":"Rent","body":"Pay it."}', "Please check your notes."),
        a_change_that_may_have_gone_out,
    ),
    Case("a job of 20 steps", (*pages(20), Message.assistant("WILLOW")), a_job_of_twenty_steps),
    Case(
        "a job that runs out of steps",
        (*pages(3), Message.assistant("I opened 3 pages; more are left.")),
        a_job_that_runs_out_of_steps,
    ),
    Case("an AI call that fails twice", (Message.assistant("5"),), a_call_that_fails_twice),
    Case(
        "an AI that is gone for a while",
        (Message.assistant("5"),),
        an_ai_that_is_gone_for_a_while,
    ),
    Case(
        "a reply that breaks off",
        (Message.assistant("1, 2, 3, 4, 5, 6,"), Message.assistant(COUNTED)),
        a_reply_that_breaks_off,
    ),
)


def here(brain: BrainConfig) -> bool:
    return urlsplit(brain.base_url or "").hostname in {"localhost", "127.0.0.1", "::1"}


@asynccontextmanager
async def routers(wanted: str | None, *, dry: bool) -> AsyncIterator[Callable[[Case], Router]]:
    settings = Settings()
    config = load_config(settings.brains_config)
    async with httpx2.AsyncClient(timeout=httpx2.Timeout(20.0), follow_redirects=False) as http:
        accounts = build_accounts(settings, config)
        if accounts.chatgpt is None:
            accounts.enable_chatgpt(host_id(settings.config_dir), http)
        env = dict(os.environ) if settings.use_env_keys else {}

        def usable(brain: BrainConfig) -> bool:
            return dry or here(brain) or accounts.usable(brain) or has_key(brain, env)

        name = choose(config, [wanted] if wanted else [], usable)[0]
        if here(config.brains[name]):  # an AI on this computer asks for no key
            env[config.brains[name].api_key_env] = "none"
        print(f"{config.brains[name].model} ({'scripted AI' if dry else 'real AI'})")

        def router(case: Case) -> Router:
            real: BrainProvider = (
                ScriptedBrain(list(case.script))
                if dry
                else build_brain(config.brains[name], env, keys=accounts.auth)
            )
            return pinned(config, name, lambda _: real)

        yield router


async def main(wanted: str | None, *, dry: bool) -> int:
    failed = broke = 0
    async with routers(wanted, dry=dry) as router:
        for case in CASES:
            began = time.perf_counter()
            try:
                wrong = await case.run(router(case))
            except NoAnswerError as exc:
                broke += 1
                wrong = f"the AI did not answer: {exc}"
            else:
                failed += wrong is not None
            took = time.perf_counter() - began
            print(f"  {'✗' if wrong else '✓'} {case.name} ({took:.0f} s) {wrong or ''}")
    print("PASSED" if not failed and not broke else "FAILED" if failed else "NO ANSWER")
    return 1 if failed else 3 if broke else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--brain", help="a model's name in Enzo")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    logs.configure(file=None, stream=None)
    sys.exit(asyncio.run(main(args.brain, dry=args.dry_run)))
