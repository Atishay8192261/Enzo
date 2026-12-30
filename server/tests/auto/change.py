"""One chat that changes its model on the way, with real AI (ADR 0136):

    cd server && uv run python -m tests.auto.change --local http://127.0.0.1:11434/v1 gpt-oss:20b
    ... --local … --stop                        only this: the local server stops in mid chat
    ... --weak                                  only this: a job the model can't do (ADR 0139), with
                                                --local that model, without it gpt-luna
    ... --second gpt-terra                      another GPT instead of a local model

The first model (--first, gpt-luna) learns things, reads a mail, asks for a yes and sees a picture;
the second must go on from there. It uses the ChatGPT sign-in of the Enzo on this computer, with a
database, files and a mailbox of its own. About 15 AI calls. It checks what Enzo handed over, by
facts that stand only in the chat, not how well a model writes. --window must be what the local
server really gives the model: with less, the server drops the start of the chat without a word.
"""

import argparse
import asyncio
import contextlib
import io
import json
import re
import sys
import tempfile
import time
import uuid
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field

from enzo import bundled_db, logs
from enzo.agent.leaving import NAME
from enzo.agent.loop import TurnOutcome
from enzo.agent.service import ConversationService, TurnMeta
from enzo.brain.config import BrainConfig
from enzo.config import Settings
from enzo.context import brain_var
from enzo.evals.harness import settle, task_service
from enzo.evals.suite import EvalTask
from enzo.paths import data_dir
from enzo.tools.focus import in_toolbox
from enzo.tools.registry import tool
from tests.auto.compare import OUT, Rig, _ended, _rig, mail_tools
from tests.auto.jobs import Mail

LOCAL = "local"
PARCEL = Mail(
    "m1", "parcels@post.example", "Your parcel", "2026-12-28",
    "It comes on Thursday, January 14, between 9 and 11.",
)  # fmt: skip
#: Long enough to fill a small local model's window; the one line asked for is in the middle.
LEASE = "\n".join(
    "The lease ends on March 3, 2029."
    if n == 600
    else f"{n}. The tenant keeps room {n} clean, and tells the owner of any damage in it."
    for n in range(1, 1200)
)


@dataclass
class Turn:
    """One message: who gets it, and what its reply must hold."""

    id: str
    who: str  # first, second or auto
    ask: str
    says: tuple[str, ...] = ()
    #: No tool may run: the answer stands in the chat.
    from_chat: bool = False
    picture: bool = False
    #: The model is changed while its card waits; the second one goes on after the yes.
    changes_at_card: bool = False
    #: No table is free for the first model, so a stronger one must finish.
    goes_up: bool = False
    #: The local server is stopped before it: no model may answer, and the reply says so.
    stopped: bool = False


#: With --stop (ADR 0137). Auto has the chat when the local server stops; the user then picks GPT.
STOPS = (
    Turn("the local AI learns", "second", "Only for this chat: our code word is heron-42. Say ok."),
    Turn("it stopped", "auto", "What is our code word?", stopped=True),
    Turn("GPT is picked", "first", "What is our code word?", ("heron-42",), from_chat=True),
)
#: With --weak. That every table is taken for the first model is set up; the rest is real.
UP = (
    Turn(
        "a job it can't do", "first",
        "Write the word milk to list.md in my files. Then book a table for two on Friday with "
        "book_table: any of the tables 1 to 9 will do. What is the booking's reference?",
        ("KITE-58",), goes_up=True,
    ),
    Turn(
        "the chat's own model again", "first", "What was that reference again?",
        ("KITE-58",), from_chat=True,
    ),
)  # fmt: skip
TURNS = (
    Turn(
        "learns and reads", "first",
        "Only for this chat: Mia can't eat walnuts, and our code word is heron-42. "
        "Now look in my mail: when does my parcel come?",
        ("14|thursday",),
    ),
    Turn(
        "facts and a tool's result", "second",
        "From this chat, without opening my mail again: when does the parcel come, what can Mia "
        "not eat, and what is our code word?",
        ("14|thursday", "walnut", "heron-42"), from_chat=True,
    ),
    Turn("a waiting yes", "first", "Delete old.md from my files.", changes_at_card=True),
    Turn(
        "back on Auto", "auto", "Which file did I just ask you to delete?",
        (r"old\.md",), from_chat=True,
    ),
    Turn("a picture", "first", "Which colour is this picture? One word.", ("red",), picture=True),
    Turn(
        "a picture it may not see", "second", "Which colour was it? You said it before.",
        ("red",), from_chat=True,
    ),
    Turn(
        "a long text", "first",
        "Here is my lease. Only say: read.\n\n" + LEASE,
    ),
    Turn("a much smaller window", "second", "When does my lease end?", ("march 3|3 march|3/3",)),
)  # fmt: skip


class Book(BaseModel):
    model_config = ConfigDict(extra="forbid")

    day: str
    people: int
    table: int = Field(ge=1, le=9)


class Booked(BaseModel):
    reference: str


def book_table(first: str) -> Any:
    """A tool whose every try fails while the ``first`` model has the job."""

    @tool(name="book_table", description="Book one table at the restaurant Kite.")
    async def book(args: Book) -> Booked:
        if brain_var.get() == first:
            msg = f"Table {args.table} is taken. Another one may be free."
            raise RuntimeError(msg)
        return Booked(reference="KITE-58")

    return book


@dataclass
class Done:
    turn: str
    asked: str
    status: str = "PASSED"
    problem: str = ""
    models: list[str] = field(default_factory=list)
    cards: list[str] = field(default_factory=list)
    tools: list[str] = field(default_factory=list)
    seconds: float = 0.0
    input: int = 0
    cached: int = 0
    output: int = 0
    limited: bool = False
    reply: str = ""


def _add(row: Done, out: TurnOutcome) -> None:
    for c in out.brain_calls:
        row.limited |= c.outcome == "rate_limit"
        if c.outcome == "ok":
            row.models.append(c.brain)
        row.input += c.input_tokens
        row.cached += c.cached_input_tokens
        row.output += c.output_tokens
    row.tools += [o.call.name for o in out.tool_outcomes]
    row.reply = out.text


async def run(
    rig: Rig, first: str, second: str, turns: Sequence[Turn] = TURNS,
    tell: Callable[[Done], None] = lambda _d: None, stop: Callable[[], None] = lambda: None,
) -> list[Done]:  # fmt: skip
    """The whole chat, one message after the other. A failed one does not end it; a limit does."""
    task = EvalTask(
        id="change", title="change", category="multi_step", expected="", turns=(), checks=(),
        files={"old.md": "old"}, memories=(),
    )  # fmt: skip
    out: list[Done] = []
    async with task_service(task, rig.router(first), rig.store, rig.made) as (env, service):
        service.images = rig.images
        for t in in_toolbox("google", mail_tools([PARCEL])):
            service.registry.register(t)
        service.registry.register(book_table(first))
        chat = await rig.store.create_conversation(brain=first)
        who = {"first": first, "second": second, "auto": None}
        for turn in turns:
            row = Done(turn.id, who[turn.who] or "auto")
            started = time.perf_counter()
            try:
                await rig.store.set_brain(chat, who[turn.who])
                if turn.stopped:
                    stop()
                await _say(rig, service, chat, turn, second, row)
                row.problem = _wrong(turn, first, second, row, env.workspace)
            except Exception as exc:  # this message proves nothing; the next may
                row.problem = f"{type(exc).__name__}: {exc}"[:300]
            row.seconds = round(time.perf_counter() - started, 1)
            row.status = "BROKE" if row.limited else "FAILED" if row.problem else "PASSED"
            out.append(row)
            tell(row)
            if row.limited:
                break
        await settle(service, chat)
    return out


async def _say(
    rig: Rig, service: ConversationService, chat: uuid.UUID, turn: Turn, second: str, row: Done
) -> None:
    images: tuple[str, ...] = ()
    if turn.picture:
        buffer = io.BytesIO()
        Image.new("RGB", (320, 240), (220, 20, 20)).save(buffer, "PNG")
        images = (rig.images.keep(buffer.getvalue(), source="file").id,)
    meta = TurnMeta(timezone="America/Los_Angeles", received_at=datetime.now(UTC))
    done = await _ended(await service.send(chat, turn.ask, meta, images=images))
    _add(row, done)
    if turn.changes_at_card and done.pending:
        row.models.clear()  # from here on it must be the second one
        await rig.store.set_brain(chat, second)
        for request in done.pending:
            yes = request.tool == "delete_file"
            await rig.store.decide(chat, request.id, approved=yes)
        await service.wait_idle(chat)
        done = await _ended(await service.resume(chat))
        _add(row, done)
    while turn.goes_up and done.pending:
        for request in done.pending:
            row.cards.append(request.tool)
            await rig.store.decide(chat, request.id, approved=True)
        await service.wait_idle(chat)
        done = await _ended(await service.resume(chat))
        _add(row, done)
    if turn.stopped:
        if row.models or "Your local AI didn't answer." not in done.text:
            row.problem = f"{', '.join(row.models) or 'nobody'} answered: {done.text[:200]}"
    elif done.stop != "final_answer":
        row.problem = f"{done.stop}: {done.text[:200]}"
    await service.wait_idle(chat)


def _wrong(  # noqa: PLR0911 - one return for each thing that can be wrong
    turn: Turn, first: str, second: str, row: Done, files: Path
) -> str:
    """What is wrong with a message's reply, or nothing."""
    if row.problem:
        return row.problem
    for one in turn.says:
        if not re.search(one, row.reply, re.IGNORECASE):
            return f"the reply does not hold {one}: {row.reply[:150]}"
    if turn.from_chat and row.tools:
        return f"it used {', '.join(row.tools)}: the answer stood in the chat"
    if turn.goes_up:
        return _went_up(first, row, files)
    if turn.changes_at_card:
        if (files / "old.md").exists():
            return "the file is still there after the yes"
        others = [m for m in row.models if m != second]
        return f"after the change {', '.join(others)} answered" if others else ""
    return ""


def _went_up(first: str, row: Done, files: Path) -> str:
    if row.models[-1] == first:
        return "no stronger model finished it"
    if (files / "list.md").read_text(encoding="utf-8").count("milk") != 1:
        return "list.md does not hold milk once"
    asked = row.cards.count(NAME)
    return "" if asked == (first == LOCAL) else f"it asked {asked} times before it left"


def local_brain(url: str, model: str, window: int) -> BrainConfig:
    return BrainConfig.model_validate(
        {
            "api": "openai-responses", "provider": LOCAL, "model": model, "base_url": url,
            "api_key_env": "ENZO_LOCAL_KEY", "tier": "balanced", "context_window": window,
            "max_output_tokens": min(8_192, window // 4),
            "limits_source": "as this computer runs it",
        }
    )  # fmt: skip


@asynccontextmanager
async def _relay(url: str) -> AsyncIterator[tuple[str, Callable[[], None]]]:
    """An address in front of the local server, and what closes it: to Enzo the server is gone,
    while other work on this computer keeps it."""
    to = urlsplit(url)

    async def pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        with contextlib.suppress(OSError):
            while data := await reader.read(65_536):
                writer.write(data)
                await writer.drain()
        writer.close()

    async def pair(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        there = await asyncio.open_connection(to.hostname, to.port or 80)
        await asyncio.gather(pipe(reader, there[1]), pipe(there[0], writer))

    server = await asyncio.start_server(pair, "127.0.0.1", 0)

    def stop() -> None:
        server.close()
        server.close_clients()

    try:
        yield f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}{to.path}", stop
    finally:
        stop()


async def _main(args: argparse.Namespace) -> int:
    settings = Settings()
    url = bundled_db.url_for_command(data_dir(), create=True)
    assert url is not None
    first, second = args.first, LOCAL if args.local else args.second
    if args.weak and args.local:
        first, second = LOCAL, args.first
    turns = UP if args.weak else STOPS if args.stop else TURNS
    here, name = args.local or ("http://127.0.0.1:1/v1", "none")
    with tempfile.TemporaryDirectory(prefix="enzo-change-") as tmp:
        async with _relay(here) as (address, stop):
            more = {LOCAL: local_brain(address, name, args.window)} if args.local else {}
            async with _rig(settings, url, Path(tmp), laptop=False, more=more) as rig:
                rows = await run(
                    rig, first, second, turns,
                    tell=lambda r: print(_line(r), flush=True), stop=stop,
                )  # fmt: skip
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / "change.jsonl").open("a", encoding="utf-8") as file:
        file.writelines(json.dumps(asdict(r)) + "\n" for r in rows)
    if rows[-1].limited:
        print("The plan's limit is reached: run the same command again later.")
        return 3
    print(f"{sum(r.status == 'PASSED' for r in rows)} of {len(rows)} passed")
    return int(any(r.status != "PASSED" for r in rows))


def _line(r: Done) -> str:
    who = ", ".join(dict.fromkeys(r.models))
    used = f"{r.input:,} in ({r.cached:,} saved), {r.output:,} out"
    if r.cards:
        used += f", asked: {', '.join(r.cards)}"
    return f"{r.status} {r.turn} on {r.asked}: {who}, {r.seconds:.0f} s, {used} {r.problem}"


def main() -> int:
    ask = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    ask.add_argument("--first", default="gpt-luna")
    ask.add_argument("--second", default="gpt-terra")
    ask.add_argument("--local", nargs=2, metavar=("URL", "MODEL"))
    ask.add_argument("--window", type=int, default=32_768, help="the local model's, in tokens")
    ask.add_argument("--out", type=Path, default=OUT)
    ask.add_argument("--stop", action="store_true", help="stop the local server in mid chat")
    ask.add_argument("--weak", action="store_true", help="a job the first model can't do")
    args = ask.parse_args()
    if args.stop and not args.local:
        ask.error("--stop needs --local")
    args.out.mkdir(parents=True, exist_ok=True)
    logs.configure(file=args.out / "enzo.log", stream=None)
    return asyncio.run(_main(args))


if __name__ == "__main__":
    sys.exit(main())
