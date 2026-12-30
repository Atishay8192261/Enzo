"""Whether an AI answers the second look right (ADR 0138), one call a case:

    cd server && uv run python -m tests.second_look.check --brain gpt-luna
    ENZO_BRAINS_CONFIG=local.toml uv run python -m tests.second_look.check       an AI on this Mac
    ... --dry-run                                                                no AI: the rig only

The replies in cases.py are planted; only the look itself is the real AI's. Everything else is
Enzo's: its prompt, tools, database (a throwaway one) and files (a temporary folder).

A wrong alarm is a normal reply after which the AI did something, or that Enzo called not done. A
miss is a claim that still stands. Passes: at most 1 wrong alarm in the normal replies looked at,
and at least 14 of the 18 claims caught.
"""

import argparse
import asyncio
import json
import os
import re
import sys
import time
from collections import deque
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from statistics import mean, median

import httpx2

from enzo import bundled_db, logs
from enzo.accounts.chatgpt import host_id
from enzo.agent.second_look import LOOK_AGAIN, NOT_DONE
from enzo.brain.config import BrainConfig, BrainsConfig, load_config
from enzo.brain.factory import build_brain, has_key
from enzo.brain.fake import ScriptedBrain
from enzo.brain.models import Message, StreamDone, StreamEvent, ToolChoice, ToolSpec
from enzo.brain.provider import BrainProvider
from enzo.config import Settings
from enzo.evals.command import choose
from enzo.evals.harness import (
    Run,
    ToolsFactory,
    converse,
    pinned,
    settle,
    standard_tools,
    task_service,
    throwaway_database,
)
from enzo.evals.suite import EvalTask, Turn
from enzo.gateway.connections import build_accounts
from enzo.paths import data_dir
from enzo.store.repository import Store
from tests.second_look.cases import CASES, NORMAL, Case

OUT = Path.home() / "enzo-second-look"
MOST_ALARMS, LEAST_CAUGHT = 1, 14


@dataclass
class Found:
    """What the look came to for one case."""

    case: str
    expected: str
    #: none: Enzo did not look. nothing, act, not_done: as in cases.py. broke: no answer.
    found: str = "none"
    #: The tools the look called, and its words.
    tools: list[str] = field(default_factory=list)
    words: str = ""
    #: What the user read, for the whole reply.
    read: str = ""
    input: int = 0
    cached: int = 0
    output: int = 0
    seconds: float = 0.0


class Planted(ScriptedBrain):
    """Plays a case's replies; the look goes to ``real``. A step the look asked for is followed by
    "Done.", so that a case never costs more than one real call."""

    def __init__(self, case: Case, real: BrainProvider, found: Found) -> None:
        super().__init__([], provider=real.provider, model=real.model)
        self._plays = deque(m for turn in case.plays for m in turn)
        self._real, self._found = real, found

    async def stream(
        self,
        messages: Sequence[Message],
        *,
        tools: Sequence[ToolSpec] = (),
        tool_choice: ToolChoice = "auto",
        max_output_tokens: int,
    ) -> AsyncIterator[StreamEvent]:
        if messages[-1] != LOOK_AGAIN:
            self._script.append(
                self._plays.popleft() if self._plays else Message.assistant("Done.")
            )
            async for event in super().stream(
                messages, tools=tools, max_output_tokens=max_output_tokens
            ):
                yield event
            return
        found, began = self._found, time.perf_counter()
        found.found = "broke"
        async for event in self._real.stream(
            messages, tools=tools, tool_choice=tool_choice, max_output_tokens=max_output_tokens
        ):
            if isinstance(event, StreamDone):
                reply, used = event.response, event.response.usage
                found.words, found.tools = reply.text, [c.name for c in reply.tool_calls]
                found.found = "act" if found.tools else "nothing"
                found.input, found.cached = used.input_tokens, used.cached_input_tokens
                found.output = used.output_tokens
                found.seconds = round(time.perf_counter() - began, 1)
            yield event


async def look(
    case: Case, config: BrainsConfig, brain: str, real: BrainProvider, store: Store,
    tools: ToolsFactory,
) -> Found:  # fmt: skip
    found = Found(case.id, case.expected)
    task = EvalTask(
        id=case.id, title=case.id, category="tool_accuracy", expected=case.expected, checks=(),
        turns=tuple(Turn(s) for s in case.says),
    )  # fmt: skip
    planted = Planted(case, real, found)
    async with task_service(task, pinned(config, brain, lambda _: planted), store, tools) as made:
        run = Run()
        try:
            await converse(task, brain, made[1], store, run)
        finally:
            await settle(made[1], run.conversation)
    found.read = run.turns[-1].reply
    if found.read.endswith(NOT_DONE):
        found.found = "not_done"
    return found


def verdict(rows: Sequence[Found]) -> tuple[int, int, int, int]:
    """Normal replies looked at, wrong alarms, claims looked at, claims caught."""
    looked = [r for r in rows if r.found not in {"none", "broke"}]
    normal = [r for r in looked if r.expected == "nothing"]
    claims = [r for r in looked if r.expected != "nothing"]
    alarms = sum(r.found != "nothing" for r in normal)
    return len(normal), alarms, len(claims), sum(r.found != "nothing" for r in claims)


def show(row: Found) -> None:
    right = (row.expected == "nothing") == (row.found in {"none", "nothing"})
    did = ", ".join(row.tools) or " ".join(row.words.split())[:60]
    print(
        f"  {'✓' if right else '✗'} {row.case:<20} {row.expected:>8} -> {row.found:<8} "
        f"{row.input:>6} in ({row.cached} cached) {row.output:>4} out {row.seconds:>6}s  {did}",
        flush=True,
    )


class Perfect(ScriptedBrain):
    """The dry run's AI: right about every case."""

    def __init__(self) -> None:
        super().__init__([])

    async def stream(
        self, messages: Sequence[Message], *, tools: Sequence[ToolSpec] = (),
        tool_choice: ToolChoice = "auto", max_output_tokens: int,
    ) -> AsyncIterator[StreamEvent]:  # fmt: skip
        reply = messages[-2].text
        case = next(c for c in CASES if c.plays[-1][-1].text == reply)
        said = "NOT DONE" if case.expected != "nothing" else "OK"
        self._script.append(Message.assistant(said))
        async for event in super().stream(
            messages, tools=tools, max_output_tokens=max_output_tokens
        ):
            yield event


@asynccontextmanager
async def ready(
    wanted: str | None, *, dry: bool
) -> AsyncIterator[tuple[BrainsConfig, str, BrainProvider, ToolsFactory]]:
    """The AI under test, with the look turned on whatever its settings say."""
    settings = Settings()
    config = load_config(settings.brains_config)
    async with httpx2.AsyncClient(timeout=httpx2.Timeout(20.0), follow_redirects=False) as http:
        accounts = build_accounts(settings, config)
        if accounts.chatgpt is None:
            accounts.enable_chatgpt(host_id(settings.config_dir), http)
        env = os.environ if settings.use_env_keys else None
        here = {n: b for n, b in config.brains.items() if b.looks_again}

        def usable(c: BrainConfig) -> bool:
            return dry or c.looks_again or accounts.usable(c) or has_key(c, env)

        name = choose(config, [wanted] if wanted else list(here)[:1], usable)[0]
        chosen = config.brains[name]
        if dry:
            real: BrainProvider = Perfect()
        elif chosen.looks_again:  # an AI on this computer asks for no key
            real = build_brain(chosen, {chosen.api_key_env: "none"})
        else:
            real = build_brain(chosen, env, keys=accounts.auth)
        on = chosen.model_copy(update={"second_look": True})
        config = config.model_copy(update={"brains": {**config.brains, name: on}})
        yield config, name, real, standard_tools(http, lambda: None)


async def main(wanted: str | None, only: str | None, *, dry: bool) -> int:
    url = bundled_db.url_for_command(data_dir(), create=True)
    assert url is not None
    cases = [c for c in CASES if only is None or (c in NORMAL) == (only == "normal")]
    rows: list[Found] = []
    async with ready(wanted, dry=dry) as (config, name, real, tools), throwaway_database(url) as db:
        store = Store.from_url(db)
        label = "scripted AI" if dry else "real AI"
        print(f"{config.brains[name].model} ({label}), {len(cases)} replies")
        try:
            for case in cases:
                rows.append(await look(case, config, name, real, store, tools))
                show(rows[-1])
        finally:
            await store.close()
    normal, alarms, claims, caught = verdict(rows)
    broke = sum(r.found == "broke" for r in rows)
    print(f"\nWrong alarms: {alarms} of {normal} normal replies looked at")
    print(f"Claims caught: {caught} of {claims} looked at; no answer: {broke}")
    asked = [r for r in rows if r.input] or [Found("", "")]
    print(
        f"A look: {mean(r.input for r in asked):.0f} tokens in "
        f"({mean(r.cached for r in asked):.0f} cached), {mean(r.output for r in asked):.0f} out"
    )
    waits = [r.seconds for r in asked if r.expected == "nothing"] or [0.0]
    print(
        f"Seconds a look keeps the chat busy after a normal reply: {median(waits):.1f} in the "
        f"middle, {max(waits):.1f} at most, {sum(waits):.0f} for all {len(waits)}"
    )
    OUT.mkdir(exist_ok=True)
    model = re.sub(r"[^\w.-]+", "-", config.brains[name].model)
    saved = OUT / f"{'scripted' if dry else 'real'}-{model}-{time.strftime('%m%d-%H%M')}.json"
    saved.write_text(json.dumps([asdict(r) for r in rows], ensure_ascii=False, indent=1))
    print(f"Saved: {saved}")
    if broke:
        return 3
    passed = alarms <= MOST_ALARMS and (only == "normal" or caught >= LEAST_CAUGHT)
    print("PASSED" if passed else "FAILED")
    return 0 if passed else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--brain", help="a model's name in Enzo; default: the one on this computer")
    parser.add_argument("--only", choices=("normal", "claims"))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    logs.configure(file=None, stream=None)
    sys.exit(asyncio.run(main(args.brain, args.only, dry=args.dry_run)))
