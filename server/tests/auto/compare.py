"""Real jobs on each model, on today's Auto and on the new one, in one command (ADR 0133):

    cd server && uv run python -m tests.auto.compare                what decides, first things first
    ... --plan                                                       what is left to do; no AI used
    ... --jobs laptop --on gpt-luna gpt-sol                          these jobs on these
    ... --show                                                       only the tables again

Everyday jobs come first: mail, web, files, code, plain questions (ADR 0134). Then the laptop's.
It uses the ChatGPT sign-in (or the key) of the Enzo on this computer, as `enzo eval` does, with
a database, files and memory of its own. Laptop jobs really click and type on this Mac: the
terminal needs Screen Recording and Accessibility (`enzo doctor`), TextEdit and Calculator must be
closed, and nobody may use the Mac meanwhile (Esc stops the job). They leave one note called
"enzo-…" each in Notes, and their files in ~/EnzoLaptopTest.

One job at a time. Each result is saved as it ends in ~/enzo-auto-test: the same command goes on
where it stopped. At the plan's limit it stops (exit code 3), and the job it was in counts for
nothing and is done again.
"""

import argparse
import asyncio
import contextvars
import json
import os
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import AsyncIterator, Callable, Collection, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx2
import psutil
from pydantic import BaseModel, ConfigDict, Field

from enzo import bundled_db, logs
from enzo.accounts.chatgpt import host_id
from enzo.agent.approvals import ApprovalRequest
from enzo.agent.loop import DEFAULT_MAX_STEPS, SCREEN_STEPS, TurnDone, TurnOutcome
from enzo.agent.service import ConversationService, TurnFailed, TurnMeta
from enzo.brain.config import BrainConfig, BrainsConfig, load_config
from enzo.brain.factory import build_brain, has_key
from enzo.brain.router import BrainFactory, Router
from enzo.browser.session import Browsers
from enzo.browser.tools import browser_tools
from enzo.config import Settings
from enzo.desktop import backend
from enzo.desktop.overlay import Overlay
from enzo.desktop.session import MAX_NODES, Desktops
from enzo.desktop.tools import desktop_tools
from enzo.evals.harness import (
    ToolsFactory,
    settle,
    standard_tools,
    task_service,
    throwaway_database,
)
from enzo.evals.suite import EvalTask, SeedMemory
from enzo.gateway.connections import build_accounts
from enzo.images.store import ImageStore
from enzo.paths import data_dir
from enzo.schedule.bus import Bus
from enzo.store.repository import Store
from enzo.subagents import HelperStore, Subagents, reading_tool, subagent_tools
from enzo.tools import Tool, tool
from enzo.tools.focus import in_toolbox
from tests.auto.jobs import JOBS, Job, Mail, Seen, Window, prepare

OUT = Path.home() / "enzo-auto-test"
LAPTOP_FOLDER = Path.home() / "EnzoLaptopTest"
#: Auto as it was before ADR 0133: the length of the message decides, once.
BEFORE = "auto-before"
AUTO = "auto"
#: Auto with Terra as the helper that reads, not Luna: is the lighter one good enough?
TERRA_READS = "auto-terra-reads"
AUTOS = (AUTO, BEFORE, TERRA_READS)
MODELS = ("gpt-luna", "gpt-terra", "gpt-sol", "gpt-astra")
#: What decides comes first, so a limit in the middle still leaves an answer: is Auto better at
#: laptop jobs than the small model that failed, and than Auto before? Then its other jobs, and
#: then the strongest model, only on laptop jobs that Auto or Auto before did not get done.
#: Everyday jobs: Auto now against before; whether Luna alone would do for the easy ones; and
#: whether Terra reads better.
PLAN: tuple[tuple[Callable[[Job], bool], tuple[str, ...]], ...] = (
    (lambda j: not j.laptop, (AUTO, BEFORE)),
    (lambda j: j.level == "easy", ("gpt-luna",)),
    (lambda j: j.reads_a_lot, (TERRA_READS,)),
    (lambda j: j.laptop, (AUTO, "gpt-terra", "gpt-luna")),
    (lambda j: j.laptop, (BEFORE,)),
    (lambda j: j.laptop, ("gpt-astra",)),
)
#: The only apps a laptop job may open, and words on a card that always get a no.
APPS = {"textedit", "calculator", "finder", "notes"}
NEVER = ("delete", "trash", "send", "empty", "buy", "password")
JOB_S = 900.0
#: More yeses than any job here needs.
ROUNDS = 60


@dataclass
class Row:
    job: str
    on: str
    n: int
    commit: str
    status: str = "BROKE"
    problem: str = ""
    seconds: float = 0.0
    replies: int = 0
    #: Helpers it started; what they used is in the numbers below.
    helpers: int = 0
    #: How many replies each model gave, in the order they came.
    models: dict[str, int] = field(default_factory=dict)
    input: int = 0
    cached: int = 0
    output: int = 0
    #: At API prices; a ChatGPT plan pays none of it.
    usd: float = 0.0
    #: A call the plan's limit refused: whatever came of the job, it was not a fair try.
    limited: bool = False
    stop: str = ""
    reply: str = ""
    at: str = ""


def without_jobs(config: BrainsConfig) -> BrainsConfig:
    """The settings of Auto before: no job, no brain made for one, no moving up, no helper that
    reads, a long message is a hard one, and a loaded tool changes the list."""
    was = config.routing
    routing = was.model_copy(
        update={
            "jobs": {},
            "made_for": {},
            "trouble": was.trouble.model_copy(update={"failed_steps": 10**6}),
            "tasks": {**was.tasks, "reading": config.tier_of("streaming")},
            "classify": was.classify.model_copy(update={"long_message_chars": 20_000}),
        }
    )
    brains = {n: b.model_copy(update={"late_tools": False}) for n, b in config.brains.items()}
    return config.model_copy(update={"routing": routing, "brains": brains})


def terra_reads(config: BrainsConfig) -> BrainsConfig:
    was = config.routing
    routing = was.model_copy(
        update={
            "tasks": {**was.tasks, "reading": "balanced"},
            "made_for": {**was.made_for, "reading": ("gpt-terra",)},
        }
    )
    return config.model_copy(update={"routing": routing})


class _MailArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SearchMail(_MailArgs):
    query: str = Field(default="", description="Gmail search words. Empty: every mail.")


class OpenMail(_MailArgs):
    threadId: str = Field(description="The mail's id, from the search.")  # noqa: N815 - as Gmail's


class MailFound(BaseModel):
    threads: list[dict[str, str]]


def mail_tools(mail: Sequence[Mail]) -> list[Tool[Any, Any]]:
    """A made-up mailbox behind Gmail's two reading tools. The search gives every mail: how well a
    model writes a search is not what is compared."""

    @tool(
        name="gmail_search_threads",
        description="Lists email threads from the user's mailbox.",
        untrusted_output=True,
        reads=True,
    )
    async def search(_p: SearchMail) -> MailFound:
        return MailFound(
            threads=[
                {"id": m.id, "from": m.sender, "subject": m.subject, "date": m.date} for m in mail
            ]
        )

    @tool(
        name="gmail_get_thread",
        description="Reads one email thread, whole.",
        untrusted_output=True,
        reads=True,
    )
    async def get(p: OpenMail) -> MailFound:
        return MailFound(threads=[asdict(m) for m in mail if m.id == p.threadId])

    return [search, get] if mail else []


def says_yes(job: Job, request: ApprovalRequest) -> bool:
    if not request.tool.startswith("computer_"):
        return request.tool in job.approve
    args = request.arguments
    named = [
        *(args.get("apps") or []),
        *([args["name"]] if request.tool == "computer_open_app" else []),
    ]
    if any(str(app).casefold() not in APPS for app in named):
        return False
    said = (request.summary or "").casefold()
    return job.laptop and not any(word in said for word in NEVER)


@dataclass
class Rig:
    """What every job runs on."""

    config: BrainsConfig
    build: BrainFactory
    available: Any
    store: Store
    tools: ToolsFactory
    images: ImageStore
    http: httpx2.AsyncClient
    desktops: Desktops | None = None
    browsers: Browsers | None = None

    def router(self, on: str) -> Router:
        change = {BEFORE: without_jobs, TERRA_READS: terra_reads}.get(on)
        config = change(self.config) if change else self.config
        return Router(config, build=self.build, available=self.available, images=self.images)

    def made(self, env: Any) -> list[Any]:
        out = list(self.tools(env))
        if self.browsers is not None:
            out += in_toolbox("browser", browser_tools(self.browsers, self.images))
        if self.desktops is not None:
            out += in_toolbox("computer", desktop_tools(self.desktops, self.images))
        return out

    async def window(self, app: str) -> str:
        """What an app shows, read by its elements."""
        if self.desktops is None:
            return ""
        running, _ = await self.desktops.find(app)
        if running is None:
            return ""
        tree = await self.desktops.run(lambda b: b.tree(running, MAX_NODES))
        return "\n".join(f"{n.name}\n{n.value or ''}" for n in tree.nodes) if tree else ""


async def run_job(rig: Rig, job: Job, on: str, row: Row, folder: Path | None = None) -> None:
    """One job in an empty Enzo, and what it left, into ``row``."""
    task = EvalTask(
        id=job.id, title=job.id, category="multi_step", expected="", turns=(), checks=(),
        files={} if job.laptop else job.files,
        memories=tuple(SeedMemory(m) for m in job.memories),
    )  # fmt: skip
    router = rig.router(on)
    async with task_service(task, router, rig.store, rig.made) as (env, service):
        service.images = rig.images
        helpers = Subagents(service, HelperStore(rig.store.engine), Bus())
        extra = in_toolbox("helpers", subagent_tools(helpers))
        for t in (*extra, reading_tool(helpers), *in_toolbox("google", mail_tools(job.mail))):
            service.registry.register(t)
        for hook in (rig.desktops, rig.browsers):
            if hook is not None:
                service.add_hook(hook)
                hook.connect(service.stop) if isinstance(hook, Desktops) else None
        where = folder or env.workspace
        if job.laptop:
            await asyncio.to_thread(prepare, job, where)
            await asyncio.sleep(2)
        chat = await rig.store.create_conversation(brain=None if on in AUTOS else on)
        started = time.perf_counter()
        try:
            async with asyncio.timeout(JOB_S):
                await _talk(rig, job, service, chat, row, job.ask.replace("{mark}", where.name))
        except TimeoutError:
            row.status, row.problem = "FAILED", f"not done in {JOB_S:.0f} s"
        finally:
            row.seconds = round(time.perf_counter() - started, 1)
            await settle(service, chat)
            await _helpers_used(helpers, row)
            await helpers.close()
        if row.limited or row.status == "FAILED" or row.stop in ("brain_failure", ""):
            return
        page = {name: (await rig.http.get(url)).text for name, url in job.pages.items()}
        shown = {a: await rig.window(a) for a in ("Calculator", "Notes")} if job.laptop else {}
        window: Window = lambda app: shown.get(app, "")  # noqa: E731
        row.problem = await asyncio.to_thread(job.check, Seen(row.reply, where, window, page))
        row.status = "FAILED" if row.problem else "PASSED"


async def _helpers_used(helpers: Subagents, row: Row) -> None:
    """What the helpers' own chats cost: theirs is part of the job."""
    for helper in await helpers.store.recent(50):
        row.helpers += 1
        for call in await helpers.service.store.brain_calls(helper.chat_id or uuid.uuid4()):
            row.limited |= call.outcome == "rate_limit"
            if call.outcome == "ok":
                row.models[call.model] = row.models.get(call.model, 0) + 1
            row.input += call.input_tokens
            row.cached += call.cached_input_tokens
            row.output += call.output_tokens
            row.usd += float(call.api_cost_usd or call.cost_usd or 0)


async def _talk(
    rig: Rig, job: Job, service: ConversationService, chat: uuid.UUID, row: Row, ask: str
) -> None:
    meta = TurnMeta(
        timezone="America/Los_Angeles", device="enzo auto test", received_at=datetime.now(UTC)
    )
    events = await service.send(chat, ask, meta)
    for _ in range(ROUNDS):
        done = await _ended(events)
        row.stop, row.reply = done.stop, done.text
        row.replies += done.steps
        for call in done.brain_calls:
            row.limited |= call.outcome == "rate_limit"
            if call.outcome == "ok":
                row.models[call.model] = row.models.get(call.model, 0) + 1
            row.input += call.input_tokens
            row.cached += call.cached_input_tokens
            row.output += call.output_tokens
            row.usd += call.api_cost_usd or call.cost_usd or 0.0
        if done.failure:
            row.problem = f"{done.failure}: {done.text[:200]}"
        if not done.pending:
            break
        for request in done.pending:
            await rig.store.decide(chat, request.id, approved=says_yes(job, request))
        await service.wait_idle(chat)
        await asyncio.sleep(0)
        events = await service.resume(chat)
    await service.wait_idle(chat)


async def _ended(events: AsyncIterator[Any]) -> TurnOutcome:
    out = None
    async for event in events:
        if isinstance(event, TurnFailed):
            raise RuntimeError(event.message)
        if isinstance(event, TurnDone):
            out = event.outcome
    assert out is not None
    return out


# -- the tables ---------------


def saved(out: Path) -> list[Row]:
    file = out / "results.jsonl"
    lines = file.read_text(encoding="utf-8").splitlines() if file.exists() else []
    return [Row(**json.loads(line)) for line in lines]


def counted(rows: Sequence[Row]) -> list[Row]:
    """Only jobs that were really tried to the end: no limit, outage or crash is a result."""
    return [r for r in rows if r.status != "BROKE"]


def todo(
    plan: Sequence[tuple[Sequence[Job], Sequence[str]]], rows: Sequence[Row], times: int = 1
) -> list[tuple[int, Job, str]]:
    """What is left, in order. A job on the strongest model is left out of the usual plan once
    both Autos got it done."""
    have = {(r.job, r.on, r.n) for r in counted(rows)}
    done = {(r.job, r.on) for r in rows if r.status == "PASSED"}
    out = []
    for jobs, ons in plan:
        spare = ons == ("gpt-astra",) and len(plan) > 1
        out += [
            (n, job, on)
            for n in range(1, times + 1)
            for job in jobs
            for on in ons
            if (job.id, on, n) not in have
            and not (spare and {(job.id, AUTO), (job.id, BEFORE)} <= done)
        ]
    return out


def _passed(rows: Sequence[Row]) -> str:
    return f"{sum(r.status == 'PASSED' for r in rows)} of {len(rows)}"


def tables(every: Sequence[Row]) -> str:
    rows = counted(every)
    ons = list(dict.fromkeys(r.on for r in rows))
    out = ["# Auto on real jobs", "", "Checked by what each job left, not by what the model said."]
    names = ("On", "Passed", "Laptop", "Other", "Minutes", "Replies", "Tokens in", "of it cached")
    out += ["", _line([*names, "Tokens out", "At API prices"]), "|" + "---|" * 10]
    for on in ons:
        mine = [r for r in rows if r.on == on]
        laptop = [r for r in mine if r.job.startswith("laptop")]
        cells = [
            on,
            _passed(mine),
            _passed(laptop),
            _passed([r for r in mine if r not in laptop]),
            f"{sum(r.seconds for r in mine) / 60:.1f}",
            str(sum(r.replies for r in mine)),
            f"{sum(r.input for r in mine):,}",
            f"{sum(r.cached for r in mine):,}",
            f"{sum(r.output for r in mine):,}",
            f"${sum(r.usd for r in mine):.2f}",
        ]
        out.append(_line(cells))
    out += ["", _line(["Job", *ons]), "|" + "---|" * (len(ons) + 1)]
    for job in dict.fromkeys(r.job for r in rows):
        cells = [job]
        for on in ons:
            mine = [r for r in rows if (r.job, r.on) == (job, on)]
            who = ", ".join(dict.fromkeys(m for r in mine for m in r.models))
            took = sum(r.seconds for r in mine) / max(len(mine), 1)
            cells.append(f"{_passed(mine)}, {took:.0f} s ({who})" if mine else "")
        out.append(_line(cells))
    if wrong := [r for r in rows if r.status != "PASSED"]:
        out += ["", "## What went wrong", ""]
        out += [f"- {r.job} on {r.on}: {r.status}, {r.stop}. {r.problem}" for r in wrong]
    if broke := [r for r in every if r.status == "BROKE"]:
        out += ["", "## Not counted: cut off, and done again by the same command", ""]
        out += [f"- {r.job} on {r.on}: {r.problem}" for r in broke]
    return "\n".join(out) + "\n"


def _line(cells: Sequence[str]) -> str:
    return f"| {' | '.join(cells)} |"


# -- the command ---------------


@asynccontextmanager
async def _rig(
    settings: Settings,
    url: str,
    tmp: Path,
    *,
    laptop: bool,
    more: Mapping[str, BrainConfig] | None = None,
) -> AsyncIterator[Rig]:
    """``more``: models on this computer, which need no account."""
    config = load_config(settings.brains_config)
    own = list((more or {}).values())
    config = config.model_copy(update={"brains": {**config.brains, **(more or {})}})
    async with httpx2.AsyncClient(timeout=20.0, follow_redirects=True) as http:
        accounts = build_accounts(settings, config)
        if accounts.chatgpt is None:
            accounts.enable_chatgpt(host_id(settings.config_dir), http)
        env = os.environ if settings.use_env_keys else None

        def usable(c: BrainConfig) -> bool:
            return c in own or accounts.usable(c) or has_key(c, env)

        async def quiet(_title: str, _body: str) -> bool:
            return False

        desktops = (
            Desktops(backend, visions=list(config.vision.values()), signs=Overlay)
            if laptop
            else None
        )
        browsers = Browsers(
            tmp / "browser", executable=settings.browser_path, headless=True,
            own_port=settings.port, notify_user=quiet,
        )  # fmt: skip
        async with throwaway_database(url) as empty:
            store = Store.from_url(empty)
            try:
                yield Rig(
                    config,
                    lambda c: (
                        build_brain(c, {c.api_key_env: "none"})
                        if c in own
                        else build_brain(c, env, keys=accounts.auth)
                    ),
                    usable, store,
                    standard_tools(http, lambda: accounts.api_key("tavily")),
                    ImageStore(tmp / "images"), http, desktops, browsers,
                )  # fmt: skip
            finally:
                await browsers.close_all()
                if desktops is not None:
                    await desktops.close_all()
                await store.close()


def _quit_apps() -> None:
    """The two apps the laptop jobs opened: closed before, so nothing of the person's is in them."""
    for p in psutil.process_iter(["name"]):
        if p.info["name"] in ("TextEdit", "Calculator"):
            p.terminate()


def _open_apps() -> list[str]:
    names = {p.info["name"] for p in psutil.process_iter(["name"])}
    return sorted(names & {"TextEdit", "Calculator"})


def left(
    plan: Sequence[tuple[Sequence[Job], Sequence[str]]],
    rows: Sequence[Row],
    out: Collection[str],
    times: int,
) -> str:
    """How much is left, with the AI replies per job seen so far (each is one call)."""
    ways = [t for t in todo(plan, rows, times) if t[2] not in out]
    most = sum(SCREEN_STEPS if j.laptop else DEFAULT_MAX_STEPS for _, j, _ in ways)
    lines = [f"{len(ways)} jobs left, {most} AI calls at the very most."]
    if tried := counted(rows):
        each = sum(r.replies for r in tried) / len(tried)
        lines.append(f"At the {each:.0f} calls a job took so far: about {each * len(ways):.0f}.")
    lines += [f"  {job.id} on {on}" for _, job, on in ways]
    return "\n".join(lines)


async def _run(
    args: argparse.Namespace, plan: list[tuple[list[Job], tuple[str, ...]]], commit: str
) -> int:
    settings = Settings()
    url = bundled_db.url_for_command(data_dir(), create=True)
    assert url is not None
    laptop = any(j.laptop for jobs, _ in plan for j in jobs)
    rows = [r for r in saved(args.out) if r.commit == commit]
    with tempfile.TemporaryDirectory(prefix="enzo-auto-") as tmp:
        async with _rig(settings, url, Path(tmp), laptop=laptop) as rig:
            named = [on for _, ons in plan for on in ons if on in rig.config.brains]
            out = {m for m in (*named, "gpt-terra", "gpt-astra") if not rig.router(m).available(m)}
            if out:  # from the account's own list of models, so no AI call finds it out
                print(f"· not on this account's list, left out: {', '.join(sorted(out))}")
            if args.plan:
                print(left(plan, rows, out, args.times))
                return 0
            if laptop and rig.desktops and (problem := (await rig.desktops.readiness()).problem()):
                print(f"✗ {problem}")
                return 1
            tried: set[tuple[int, str, str]] = set()  # each once: the same command tries again
            broken = 0
            while ways := [
                t
                for t in todo(plan, rows, args.times)
                if t[2] not in out and (t[0], t[1].id, t[2]) not in tried
            ]:
                n, job, on = ways[0]
                tried.add((n, job.id, on))
                row = Row(job.id, on, n, commit, at=datetime.now(UTC).isoformat(timespec="seconds"))
                folder = LAPTOP_FOLDER / f"enzo-{uuid.uuid4().hex[:6]}" if job.laptop else None
                try:  # a context of its own: the chat of the last job must not leak in
                    await asyncio.create_task(
                        run_job(rig, job, on, row, folder), context=contextvars.Context()
                    )
                except Exception as exc:  # this job proves nothing; the next may
                    row.problem = f"{type(exc).__name__}: {exc}"[:300]
                if row.limited:
                    row.status, row.problem = "BROKE", "rate_limit: the plan's limit was reached"
                rows.append(row)
                if job.laptop:
                    _quit_apps()
                args.out.mkdir(parents=True, exist_ok=True)
                with (args.out / "results.jsonl").open("a", encoding="utf-8") as file:
                    file.write(json.dumps(asdict(row)) + "\n")
                who = ", ".join(f"{m} x{k}" for m, k in row.models.items())
                what = f"{len(ways) - 1} left. {row.status} {job.id} on {on}"
                print(f"{what}: {row.seconds:.0f} s, {who} {row.problem}", flush=True)
                if row.limited:
                    print("The plan's limit is reached: run the same command again later.")
                    return 3
                broken = broken + 1 if row.status == "BROKE" else 0
                if on in MODELS and row.problem.startswith("bad_request"):
                    print(f"· the account refused {on}: left out")
                    out.add(on)
                elif broken == 3 or row.problem.startswith(("not_connected", "auth")):
                    print("Stopped: the next job would most likely break the same way.")
                    return 1
    return 0


def main() -> int:
    ask = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    ask.add_argument("--jobs", nargs="*", default=[""], help="ids, or how they start")
    ask.add_argument("--plan", action="store_true")
    ask.add_argument("--on", nargs="*", help="models, auto or auto-before")
    ask.add_argument("--times", type=int, default=1)
    ask.add_argument("--out", type=Path, default=OUT)
    ask.add_argument("--show", action="store_true")
    args = ask.parse_args()
    git = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
    )
    commit = git.stdout.strip()
    jobs = [j for j in JOBS.values() if any(j.id.startswith(w) for w in args.jobs)]
    if sys.platform != "darwin" and any(j.laptop for j in jobs):
        jobs = [j for j in jobs if not j.laptop]
        print("· the laptop jobs need a Mac: left out")
    plan = (
        [(jobs, tuple(args.on))]
        if args.on
        else [([j for j in jobs if of(j)], ons) for of, ons in PLAN]
    )
    code = 0
    if not args.show:
        if not args.plan and any(j.laptop for j in jobs) and (apps := _open_apps()):
            print(f"✗ close {' and '.join(apps)} first: the jobs start and quit them")
            return 1
        args.out.mkdir(parents=True, exist_ok=True)
        logs.configure(file=args.out / "enzo.log", stream=None)
        code = asyncio.run(_run(args, plan, commit))
        if args.plan:
            return code
    if rows := [r for r in saved(args.out) if r.commit == commit]:
        (args.out / "RESULTS.md").write_text(tables(rows), encoding="utf-8")
        print("\n" + tables(rows) + f"\n{args.out / 'RESULTS.md'}")
    return code


if __name__ == "__main__":
    sys.exit(main())
