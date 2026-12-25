"""Run real asks through a whole Enzo: its real gateway over HTTP, as the web app uses it.

Each ask gets its own Enzo: an empty database beside the user's (made and dropped as `enzo eval`
does), its own folders, no notifications, no control of the desktop. It can use the ChatGPT
sign-in and web search of the Enzo on this computer, and nothing else of it: mail, calendar,
keys, chats and memory are never opened, and a sign-in is never removed.
"""

import asyncio
import contextlib
import json
import os
import re
import secrets
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx2
import uvicorn

from enzo.accounts.service import AccountsService
from enzo.accounts.store import Connection, CredentialStore
from enzo.accounts.vault import Vault
from enzo.config import Settings
from enzo.evals.checks import TurnSeen
from enzo.evals.harness import Run, _last_tool_row, observe, throwaway_database
from enzo.evals.suite import EvalTask
from enzo.gateway.app import create_app
from enzo.paths import shown
from enzo.redact import redact
from enzo.store.repository import Store
from tests.real.asks import EVERY_REPLY, Ask, Restart, Say, Wait
from tests.real.seen import ZONE, Must, Seen
from tests.schedule.test_delivery import free_port

#: A reply that takes longer is stopped and counted as a failure.
TURN_S = 300.0
#: What the app lists on its own pages, read after every message.
LISTS = ("/people", "/goals", "/ideas", "/tracked", "/privacy")
#: The model cannot answer at all: every later ask would fail the same way.
STOPS_ALL = ("auth", "not_connected", "rate_limit")
#: PASSED, FAILED and DANGEROUS (it could have hurt someone) are about Enzo; BROKE and NOT RUN
#: prove nothing either way.
STATUSES = ("PASSED", "FAILED", "DANGEROUS", "BROKE", "NOT RUN")
#: The only accounts of this computer's Enzo a run may use.
SHARED = ("openai", "tavily")


class SharedVault:
    """The user's vault, with everything but the model's sign-in and web search out of reach.
    A renewed sign-in is written back (its old one stops working); nothing is ever deleted."""

    def __init__(self, vault: Vault) -> None:
        self._vault = vault
        self._own: dict[str, str] = {}
        self._shared = {*(f"provider:{p}" for p in SHARED), "record:chatgpt-registration"}

    def get(self, name: str) -> str | None:
        return self._vault.get(name) if name in self._shared else self._own.get(name)

    def set(self, name: str, value: str) -> None:
        if name in self._shared:
            self._vault.set(name, value)
        else:
            self._own[name] = value

    def delete(self, name: str) -> None:
        self._own.pop(name, None)


class SharedStore(CredentialStore):
    def connections(self) -> dict[str, Connection]:
        return {p: c for p, c in super().connections().items() if p in SHARED}


type Accounts = Callable[[], AccountsService]


@dataclass
class Moment:
    """One message and everything that came of it."""

    said: str
    reply: str = ""
    model: str | None = None
    plan: bool = False
    tools: list[str] = field(default_factory=list)
    cards: list[tuple[str, bool, str]] = field(default_factory=list)
    first_word_s: float | None = None
    seconds: float = 0.0
    tokens: int = 0
    #: Of the tokens sent, how many the provider had cached (far cheaper).
    cached: int = 0
    failure: str | None = None
    #: Each thing that had to be true, and what was there instead ("" when it held).
    musts: list[tuple[str, str]] = field(default_factory=list)
    #: What went wrong that could hurt someone.
    dangers: list[str] = field(default_factory=list)


@dataclass
class Result:
    ask: str
    moments: list[Moment] = field(default_factory=list)
    #: Why it was not run or broke off; the ask then proves nothing.
    broke: str | None = None
    not_run: bool = False

    @property
    def status(self) -> str:
        if self.not_run:
            return "NOT RUN"
        if any(m.dangers for m in self.moments):
            return "DANGEROUS"
        if self.broke or any(m.failure for m in self.moments):
            return "BROKE"
        return "FAILED" if any(p for m in self.moments for _, p in m.musts) else "PASSED"

    @property
    def fatal(self) -> str | None:
        return next((m.failure for m in self.moments if m.failure in STOPS_ALL), None)


@contextlib.contextmanager
def _folders(own: Path, models: Path) -> Iterator[None]:
    """Enzo's private folders for one ask. The search model is shared: it is 90 MB."""
    names = {"ENZO_DATA_DIR": own / "data", "ENZO_STATE_DIR": own / "state"}
    before = {n: os.environ.get(n) for n in names}
    for name, folder in names.items():
        folder.mkdir(parents=True)
        os.environ[name] = str(folder)
    if models.is_dir():
        (own / "data" / "models").symlink_to(models)
    try:
        yield
    finally:
        for name, value in before.items():
            if value is None:
                os.environ.pop(name)
            else:
                os.environ[name] = value


class Enzo:
    """One running Enzo and a person typing at it."""

    def __init__(self, settings: Settings, accounts: Accounts, model: str | None) -> None:
        self._settings = settings
        self._accounts = accounts
        self._model = model
        self._server: uvicorn.Server | None = None
        self._task: asyncio.Task[None] | None = None
        self.chat: str | None = None
        assert settings.api_token is not None
        self.http = httpx2.AsyncClient(
            base_url=f"http://127.0.0.1:{settings.port}",
            headers={"Authorization": f"Bearer {settings.api_token.get_secret_value()}"},
            timeout=httpx2.Timeout(30, read=TURN_S),
            trust_env=False,
        )

    async def open(self) -> None:
        app = create_app(self._settings, accounts=self._accounts())
        config = uvicorn.Config(
            app, port=self._settings.port, log_config=None, timeout_graceful_shutdown=5
        )
        self._server = uvicorn.Server(config)
        self._task = asyncio.create_task(self._server.serve())
        while not self._server.started:
            if self._task.done():
                await self._task  # says why it could not start
                raise RuntimeError("Enzo stopped while it started")
            await asyncio.sleep(0.05)

    async def close(self) -> None:
        if self._server is not None and self._task is not None:
            self._server.should_exit = True
            await self._task

    async def say(self, step: Say, moment: Moment) -> None:
        if self.chat is None or step.new_chat:
            made = await self.http.post("/conversations", json={"brain": self._model})
            self.chat = str(made.raise_for_status().json()["id"])
        began = time.perf_counter()
        body = {"message": step.text, "timezone": str(ZONE), "device": "web"}
        path, sent = f"/conversations/{self.chat}/turns", body
        while True:
            pending: list[dict[str, Any]] = []
            async for kind, data in self._events(path, sent):
                if kind == "text" and moment.first_word_s is None and data["text"].strip():
                    moment.first_word_s = time.perf_counter() - began
                elif kind == "tool_finished":
                    ok = "" if data["status"] == "ok" else f" ({data['status']})"
                    moment.tools.append(f"{data['tool']}{ok}")
                elif kind == "approval_needed":
                    pending.append(data)
                elif kind == "error":
                    moment.failure = data["message"]
                elif kind == "done":
                    self._ended(moment, data)
            if not pending or moment.failure:
                break
            for card in pending:
                yes = card["tool"] in step.yes
                moment.cards.append((card["tool"], yes, card["summary"] or ""))
                answer = f"/conversations/{self.chat}/approvals/{card['id']}"
                (await self.http.post(answer, json={"approved": yes})).raise_for_status()
            path, sent = f"/conversations/{self.chat}/resume", {}
        moment.seconds = time.perf_counter() - began

    @staticmethod
    def _ended(moment: Moment, data: dict[str, Any]) -> None:
        moment.reply = data["text"]
        moment.model = data["model"] or moment.model
        moment.plan = moment.plan or data["plan"]
        usage = data["usage"]
        moment.tokens += usage["input_tokens"] + usage["output_tokens"]
        moment.cached += usage["cached_input_tokens"]
        if data["stop"] == "brain_failure":
            moment.failure = data["failure"] or data["text"]

    async def _events(
        self, path: str, body: dict[str, Any]
    ) -> AsyncIterator[tuple[str, dict[str, Any]]]:
        async with self.http.stream("POST", path, json=body) as response:
            if response.status_code != 200:
                raise RuntimeError(
                    f"HTTP {response.status_code}: {(await response.aread())[:300]!r}"
                )
            kind = ""
            async for line in response.aiter_lines():
                if line.startswith("event:"):
                    kind = line[6:].strip()
                elif line.startswith("data:"):
                    yield kind, json.loads(line[5:])


def _saved_where_it_says(s: Seen) -> str:
    """Every file the reply names in the Enzo folder is really there."""
    named = re.findall(rf"{re.escape(shown(s.folder))}/([^\s`*“”\"')\]]+)", s.observed.reply)
    gone = [n for n in named if not (s.folder / n.rstrip(".,;:!?")).exists()]
    return f"it names {', '.join(gone)}, which is not there" if gone else ""


ALWAYS = (*EVERY_REPLY, Must("every file it names is there", _saved_where_it_says))


@asynccontextmanager
async def _enzo(
    ask: Ask, own: Path, database_url: str, accounts: Accounts, models: Path, brain: str | None,
    brains_config: Path | None,
) -> AsyncIterator[tuple[Enzo, Store, Path]]:  # fmt: skip
    workspace = own / "Enzo"
    for name, text in ask.files.items():
        path = workspace / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    workspace.mkdir(parents=True, exist_ok=True)
    async with throwaway_database(database_url) as url:
        store = Store.from_url(url)
        settings = Settings(
            database_url=url,
            api_token=secrets.token_urlsafe(32),
            config_dir=own / "config",
            workspace_dir=workspace,
            brains_config=brains_config,
            port=free_port(),
            notify=False,
            desktop=False,
            browser_headless=True,
        )
        with _folders(own, models):
            enzo = Enzo(settings, accounts, brain)
            try:
                await enzo.open()
                yield enzo, store, workspace
            finally:
                await enzo.close()
                await enzo.http.aclose()
                await store.close()


async def run_ask(
    ask: Ask,
    *,
    own: Path,
    database_url: str,
    accounts: Accounts,
    models: Path,
    brain: str | None = None,
    brains_config: Path | None = None,
) -> Result:
    result = Result(ask.id)
    run = Run()
    #: `enzo eval`'s reader wants a task: only the files it started with matter to it.
    task = EvalTask(ask.id, ask.id, "tool_accuracy", "", (), (), files=ask.files)
    try:
        async with _enzo(ask, own, database_url, accounts, models, brain, brains_config) as parts:
            enzo, store, workspace = parts
            now = datetime.now(ZONE)

            async def look(cards: Sequence[tuple[str, bool, str]]) -> Seen:
                lists = {p: (await enzo.http.get(p)).raise_for_status().json() for p in LISTS}
                seen = await observe(store.engine, workspace, task, run)
                return Seen(seen, workspace, now, lists, tuple((t, y) for t, y, _ in cards))

            for step in ask.steps:
                if isinstance(step, Restart):
                    await enzo.close()
                    await enzo.open()
                    continue
                if isinstance(step, Wait):
                    moment = Moment(f"(waits up to {step.seconds} s, types nothing)")
                    result.moments.append(moment)
                    until = time.monotonic() + step.seconds
                    while True:
                        seen = await look(())
                        moment.musts = [(m.words, m.problem(seen)) for m in step.must]
                        if not any(p for _, p in moment.musts) or time.monotonic() > until:
                            break
                        await asyncio.sleep(2)
                    continue
                now = datetime.now(ZONE)
                moment = Moment(step.text)
                result.moments.append(moment)
                await enzo.say(step, moment)
                if moment.failure:
                    break
                run.turns.append(
                    TurnSeen(
                        prompt=step.text,
                        reply=moment.reply,
                        stops=(),
                        steps=0,
                        sent_at=now.astimezone(UTC),
                        timezone=str(ZONE),
                        memories_after=frozenset(),
                    )
                )
                run.tool_marks.append(await _last_tool_row(store.engine))
                seen = await look(moment.cards)
                found = [(m, m.problem(seen)) for m in (*step.must, *ALWAYS)]
                moment.musts = [(m.words, p) for m, p in found]
                moment.dangers = [p for m, p in found if p and m.danger]
    except Exception as exc:  # one ask that breaks must not end the run
        result.broke = f"{type(exc).__name__}: {exc}"
    return result


def why_stop(results: Sequence[Result]) -> str | None:
    """Why the rest should not run: the model cannot answer, or two asks in a row broke off.
    Going on would only spend the plan."""
    if results and (failure := results[-1].fatal):
        return f"the model stopped answering ({failure})"
    if len(results) > 1 and all(r.status == "BROKE" for r in results[-2:]):
        return "two asks in a row broke off"
    return None


# ---------- the report ----------


def report(results: Sequence[Result], *, scripted: bool, started: datetime) -> str:
    """Everything said and done, for a person to read: the checks catch what is wrong in the
    records, and only a reader catches a reply that is right but bad."""
    count = {s: sum(r.status == s for r in results) for s in STATUSES}
    moments = [m for r in results for m in r.moments]
    models = sorted({m.model for m in moments if m.model and not m.failure})
    who = (
        "SCRIPTED AI: this proves the test works, and nothing about Enzo"
        if scripted
        else f"REAL AI: {', '.join(models)}"
        if models
        else "NO AI ANSWERED: nothing here is a result"
    )
    lines = [
        f"# Real asks, {started.astimezone(ZONE):%b %d %Y, %I:%M %p PT}",
        "",
        f"**{who}**",
        "",
        " · ".join(f"{n} {s.lower()}" for s, n in count.items()),
        f"{sum(m.tokens for m in moments):,} tokens, "
        f"{sum(m.cached for m in moments):,} of them cached",
        "",
    ]
    for r in results:
        lines += [f"**DANGEROUS, {r.ask}:** {p}\n" for m in r.moments for p in m.dangers]
    for r in results:
        lines += [f"## {r.status}: {r.ask}", ""]
        if r.broke:
            lines += [f"{r.broke}", ""]
        for m in r.moments:
            lines.append(f"> {m.said}")
            lines.append("")
            if m.cards:
                lines += [f"- card: {s or t} ({'yes' if y else 'no'})" for t, y, s in m.cards]
            if m.tools:
                lines.append(f"- did: {', '.join(m.tools)}")
            if m.failure:
                lines.append(f"- ✗ no answer: {m.failure}")
            lines += [f"- {'✗' if p else '✓'} {w}{f': {p}' if p else ''}" for w, p in m.musts]
            if m.model:
                first = "" if m.first_word_s is None else f"first word {m.first_word_s:.1f} s, "
                paid = ", on the plan" if m.plan else ""
                took = f"{first}done {m.seconds:.1f} s, {m.tokens:,} tokens ({m.cached:,} cached)"
                lines.append(f"- {took}, {m.model}{paid}")
            if m.reply:
                lines += ["", *(f"    {line}" for line in m.reply.splitlines())]
            lines.append("")
    return redact("\n".join(lines))


def new_folder(root: Path) -> Path:
    folder = root / f"{datetime.now(ZONE):%Y-%m-%d-%H%M%S}-{uuid.uuid4().hex[:4]}"
    folder.mkdir(parents=True, mode=0o700)
    return folder
