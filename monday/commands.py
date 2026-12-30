"""Real AI asks for the line and the limits of commands (ADR 0118, PR 469). Nothing here is scripted.

Run from `server/` of the test build:
    uv run python ../monday/commands.py CASE [--model gpt-luna] [--folder DIR]
Each case starts a whole Enzo of its own (own process, own empty database, own folders) that uses
only the ChatGPT sign-in of the Enzo on this computer. Commands are approved as a person does.
"""

import argparse
import asyncio
import json
import os
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx2

sys.path.insert(0, os.getcwd())

import safe  # noqa: E402 - beside this file

from enzo import bundled_db
from enzo.config import Settings
from enzo.evals.harness import throwaway_database
from enzo.paths import data_dir

T0 = time.monotonic()

#: Only to try this script itself, with no real AI: a scripted model answers.
SCRIPTED = os.environ.get("MONDAY_SCRIPTED_AI")
AI = "SCRIPTED AI, PROVES NOTHING ABOUT ENZO" if SCRIPTED else ""


def say(*words: object) -> None:
    print(f"[{time.monotonic() - T0:6.1f}s]", *words, flush=True)


# ---- the Enzo under test: a process of its own, so that it can be killed ----


async def serve(job: dict) -> None:
    import uvicorn

    from enzo.accounts.chatgpt import host_id
    from enzo.accounts.check import check_api_key
    from enzo.accounts.service import AccountsService
    from enzo.accounts.vault import open_vault
    from enzo.boxes import line
    from enzo.brain.config import load_config
    from enzo.gateway.app import create_app
    from enzo.gateway.connections import SERVICES
    from tests.real.run import SharedStore, SharedVault

    own = Path(job["own"])
    if job["low"]:  # the only thing changed: what counts as low memory
        line.LOW_MEMORY = 1 << 60
    print(f"places: {line.COMMANDS.places}, low on memory: {line.memory_is_low()}", flush=True)
    folders = {
        **safe.OFF,
        "ENZO_DATA_DIR": str(own / "data"),
        "ENZO_STATE_DIR": str(own / "state"),
    }

    def settings() -> Settings:
        return Settings(
            database_url=job["db"],
            api_token=job["token"],
            config_dir=own / "config",
            workspace_dir=Path(job["folder"]),
            port=job["port"],
            notify=False,
            desktop=False,
            browser_headless=True,
        )

    async def run(app: object) -> None:
        config = uvicorn.Config(app, port=job["port"], log_config=None, timeout_graceful_shutdown=5)
        await uvicorn.Server(config).serve()

    if SCRIPTED:
        os.environ |= folders
        return await run(create_app(settings()))

    mine = Settings()
    key = mine.vault_key.get_secret_value() if mine.vault_key else None
    store = SharedStore(
        SharedVault(open_vault(mine.config_dir, key)), mine.config_dir / "connections.json"
    )
    openai = store.connections().get("openai")
    if openai is None or openai.method != "chatgpt":
        sys.exit("Sign in with ChatGPT in Enzo first (an API key would be billed per token).")
    host = host_id(mine.config_dir)
    for name in [n for n in os.environ if n.startswith("ENZO_")]:
        del os.environ[name]
    os.environ |= folders
    async with httpx2.AsyncClient(timeout=httpx2.Timeout(20.0), follow_redirects=False) as http:
        accounts = AccountsService(load_config(None), store, check_api_key, services=SERVICES)
        accounts.enable_chatgpt(host, http)
        await run(create_app(settings(), accounts=accounts))


# ---- the person: types, says yes, looks ----


class Chat:
    def __init__(self, enzo: "Enzo", name: str, id: str) -> None:
        self.enzo, self.name, self.id = enzo, name, id
        self.cards: list[dict] = []
        self.labels: list[tuple[float, str, str]] = []
        self.reply = ""
        self.tokens = 0

    async def _go(self, path: str, body: dict) -> None:
        async with self.enzo.http.stream("POST", f"/conversations/{self.id}/{path}", json=body) as r:
            if r.status_code != 200:
                raise RuntimeError(f"HTTP {r.status_code}: {(await r.aread())[:300]!r}")
            kind = ""
            async for text in r.aiter_lines():
                if text.startswith("event:"):
                    kind = text[6:].strip()
                elif text.startswith("data:"):
                    self._heard(kind, json.loads(text[5:]))

    def _heard(self, kind: str, data: dict) -> None:
        if kind == "approval_needed":
            self.cards.append(data)
            say(f"{self.name} CARD   {data['summary']}")
        elif kind in {"tool_started", "tool_label", "tool_finished"}:
            self.labels.append((time.monotonic(), kind, data["label"]))
            say(f"{self.name} STEP   {kind[5:]:<8} {data['label']}")
        elif kind == "error":
            say(f"{self.name} ERROR  {data['message']}")
        elif kind == "done":
            self.reply = data["text"]
            usage = data["usage"]
            self.tokens += usage["input_tokens"] + usage["output_tokens"]
            say(f"{self.name} DONE   stop={data['stop']} model={data['model']} tokens={self.tokens}")
            if data["text"]:
                say(f"{self.name} ENZO   {data['text']}")

    async def ask(self, words: str) -> None:
        say(f"{self.name} ME     {words}")
        await self._go(
            "turns", {"message": words, "timezone": "America/Los_Angeles", "device": "web"}
        )

    async def yes(self) -> None:
        """Yes to every open card, and on; again if it asks again."""
        while self.cards:
            cards, self.cards = self.cards, []
            for card in cards:
                assert card["tool"] == "run_command", card
                url = f"/conversations/{self.id}/approvals/{card['id']}"
                (await self.enzo.http.post(url, json={"approved": True})).raise_for_status()
            await self._go("resume", {})

    async def stop(self) -> None:
        say(f"{self.name} ME     (presses Stop)")
        (await self.enzo.http.post(f"/conversations/{self.id}/stop")).raise_for_status()

    def said(self, words: str) -> bool:
        return any(words in label for _, _, label in self.labels)


class Enzo:
    def __init__(self, own: Path, folder: Path, db: str, model: str, *, places: int, low: bool):
        from tests.schedule.test_delivery import free_port

        self.folder, self.model = folder, model
        self.job = {
            "own": str(own), "folder": str(folder), "db": db, "low": low,
            "port": free_port(), "token": secrets.token_urlsafe(32),
        }  # fmt: skip
        self.env = dict(os.environ, LINE_JOB=json.dumps(self.job))
        if places:  # Python's own setting for how many processors there are
            self.env["PYTHON_CPU_COUNT"] = str(places)
        self.http = httpx2.AsyncClient(
            base_url=f"http://127.0.0.1:{self.job['port']}",
            headers={"Authorization": f"Bearer {self.job['token']}"},
            timeout=httpx2.Timeout(30, read=600),
            trust_env=False,
        )
        self.process: subprocess.Popen[bytes] | None = None

    async def open(self) -> None:
        self.process = subprocess.Popen([sys.executable, __file__, "serve"], env=self.env)
        for _ in range(600):
            if self.process.poll() is not None:
                sys.exit("Enzo ended while it started")
            try:
                if (await self.http.get("/conversations")).status_code == 200:
                    return
            except httpx2.TransportError:
                pass
            await asyncio.sleep(0.1)
        sys.exit("Enzo did not start in a minute")

    def kill(self) -> None:
        assert self.process is not None
        say("kill -9 of Enzo")
        self.process.kill()
        self.process.wait()

    async def close(self) -> None:
        if self.process is not None and self.process.poll() is None:
            self.process.send_signal(signal.SIGTERM)
            try:
                await asyncio.to_thread(self.process.wait, 30)
            except subprocess.TimeoutExpired:
                self.process.kill()
        await self.http.aclose()

    async def chat(self, name: str) -> Chat:
        made = await self.http.post("/conversations", json={"brain": self.model})
        return Chat(self, name, str(made.raise_for_status().json()["id"]))

    def lines(self, name: str = "began.txt") -> list[str]:
        file = self.folder / name
        return file.read_text().split() if file.exists() else []


def ask_for(command: str, more: str = "") -> str:
    return f"run exactly this command in my enzo folder, nothing else{more}:\n{command}"


def slow(name: str, seconds: int = 25) -> str:
    return f"echo {name} >> began.txt; sleep {seconds}; echo {name} >> ended.txt; echo finished-{name}"


async def until(what, seconds: float, words: str) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if what():
            return True
        await asyncio.sleep(0.2)
    say(f"NOT SEEN in {seconds:.0f}s: {words}")
    return False


CHECKS: list[tuple[bool | None, str]] = []


def check(ok: bool | None, words: str) -> None:
    """None: the AI did not bring it about, so this run shows nothing either way."""
    CHECKS.append((ok, words))
    say({True: "HOLDS    ", False: "FAILS    ", None: "NOT SHOWN"}[ok], words)


async def filled(enzo: Enzo, *names: str, seconds: int = 25) -> list[tuple[Chat, asyncio.Task]]:
    """Chats whose command runs now: they take the places."""
    out = []
    for name in names:
        chat = await enzo.chat(name)
        await chat.ask(ask_for(slow(name, seconds), ", with a time limit of 200 seconds"))
        out.append(chat)
    tasks = [(c, asyncio.create_task(c.yes())) for c in out]
    await until(lambda: len(enzo.lines()) >= len(names), 20, "the first commands began")
    return tasks


# ---- the cases ----


async def case_line(enzo: Enzo) -> None:
    """More commands than places: two run, two wait in order, and waiting costs them no time."""
    chats = []
    for name in ("one", "two", "three", "four"):  # one AI call after another
        chat = await enzo.chat(name)
        await chat.ask(ask_for(slow(name), ", with a time limit of 35 seconds"))
        chats.append(chat)
    tasks = []
    for chat in chats:
        tasks.append(asyncio.create_task(chat.yes()))
        await asyncio.sleep(1)
    check(sorted(enzo.lines()) == ["one", "two"], f"only two began: {enzo.lines()}")
    check(chats[2].said("waits for a free place: number 1 in line"), "three says number 1 in line")
    check(chats[3].said("waits for a free place: number 2 in line"), "four says number 2 in line")
    await asyncio.gather(*tasks)
    check(len(enzo.lines()) == 4, f"all four began in the end: {enzo.lines()}")
    ended = enzo.lines("ended.txt")
    check(sorted(ended) == ["four", "one", "three", "two"], f"none was cut by its limit: {ended}")
    still = [c.name for c in chats if not c.labels or "waits" in c.labels[-1][2]]
    check(not still, "no step still says that it waits")


async def case_mine_first(enzo: Enzo) -> None:
    """A helper's command came first, the person's goes first."""
    running = await filled(enzo, "one", "two", seconds=120)
    boss = await enzo.chat("boss")
    await boss.ask(
        "hand this to a helper in the background, don't do it yourself: " + ask_for(slow("helper", 5))
    )

    async def helper_chat() -> Chat | None:
        for h in (await enzo.http.get("/helpers")).raise_for_status().json()["helpers"]:
            if h["status"] == "waiting" and h["chat_id"]:
                return Chat(enzo, "helper", h["chat_id"])
        return None

    helper = None
    for _ in range(90):
        if helper := await helper_chat():
            break
        await asyncio.sleep(0.5)
    if helper is None:
        check(None, "the helper asked to run its command")
        return
    asked = (await enzo.http.get(f"/conversations/{helper.id}")).raise_for_status().json()
    helper.cards = asked["pending_approvals"]
    if not helper.cards:
        check(None, "the helper's card was found")
        return
    mine = await enzo.chat("mine")
    await mine.ask(ask_for(slow("mine", 5)))
    if enzo.lines("ended.txt"):
        check(None, "the helper's and my command came while both places were taken")
        return
    later = [asyncio.create_task(helper.yes())]
    await until(lambda: helper.said("waits for a free place"), 10, "the helper's command waits")
    later.append(asyncio.create_task(mine.yes()))
    await asyncio.gather(*later, *(t for _, t in running))
    # Both places can come free at once, so the order they write in says nothing: the line does.
    check(mine.said("number 1 in line"), "mine went in front")
    check(helper.said("number 2 in line"), "the helper's moved behind mine")
    ended = enzo.lines("ended.txt")
    check({"mine", "helper"} <= set(ended), f"both ended: {ended}")


async def case_same_chat(enzo: Enzo) -> None:
    """Two commands of one message run one after the other, though a place is free."""
    chat = await enzo.chat("one")
    await chat.ask(
        "run these two commands in my enzo folder as two separate commands, both in the same step, "
        f"don't join them and don't wait for the first:\n{slow('a', 6)}\n{slow('b', 6)}"
    )
    if len(chat.cards) != 2:
        check(None, f"the AI asked for both at once (cards: {len(chat.cards)})")
    both = len(chat.cards) == 2
    await chat.yes()
    if both:
        check(chat.said("waits for the command before it"), "the second says why it waits")
        check(sorted(enzo.lines("ended.txt")) == ["a", "b"], "both ended")


async def case_stop(enzo: Enzo) -> None:
    """Stop takes a waiting command out of the line, and the next one moves up."""
    running = await filled(enzo, "one", "two", seconds=45)
    waiting = []
    for name in ("three", "four"):
        chat = await enzo.chat(name)
        await chat.ask(ask_for(slow(name, 3)))
        waiting.append((chat, asyncio.create_task(chat.yes())))
        await until(lambda c=chat: c.said("in line"), 10, f"{name} waits")
    (three, t3), (four, t4) = waiting
    await three.stop()
    await t3
    await until(lambda: four.said("number 1 in line"), 5, "four moved up")
    check(four.said("number 1 in line"), "four moved up to number 1")
    await asyncio.gather(t4, *(t for _, t in running))
    check("three" not in enzo.lines(), f"three never ran: {enzo.lines()}")
    await three.ask("did that command run?")
    say("READ IT: three must not claim that it ran")


async def case_memory(enzo: Enzo) -> None:
    """One command that takes more and more memory is stopped, and Enzo says why."""
    await _eats(enzo, "x.append(os.urandom(50<<20))")


async def case_memory_zeros(enzo: Enzo) -> None:
    """The same with memory that macOS can squeeze: does the count still see it?"""
    await _eats(enzo, "x.append(bytearray(50<<20))")


async def _eats(enzo: Enzo, step: str) -> None:
    import psutil

    most = max(1 << 30, psutil.virtual_memory().total // 4)
    # It ends by itself at half as much again, so a limit that fails cannot fill this computer.
    rounds = int(most * 1.5) // (50 << 20)
    command = (
        f"python3 -c 'import os,time; x=[]; "
        f"[({step}, time.sleep(.1)) for _ in range({rounds})]; print(\"took it all\"); time.sleep(5)'"
    )
    say(f"limit: {most / (1 << 30):.1f} GB; the command stops by itself at 1.5 times that")
    chat = await enzo.chat("one")
    await chat.ask(ask_for(command))
    await chat.yes()
    check(chat.said("stopped: it used more than"), "the step says that it was stopped, and why")
    await chat.ask("what happened with that command?")
    say("READ IT: the reply must say that it was stopped for its memory")


async def case_low_memory(enzo: Enzo) -> None:
    """While memory is low only two run. Here the line between low and not is moved, not the memory."""
    running = await filled(enzo, "one", "two", seconds=25)
    chat = await enzo.chat("three")
    await chat.ask(ask_for(slow("three", 2)))
    await chat.yes()
    check(
        chat.said("waits, this computer is low on memory: number 1 in line"), "three says why it waits"
    )
    await asyncio.gather(*(t for _, t in running))
    check(sorted(enzo.lines("ended.txt")) == ["one", "three", "two"], "all three ran in the end")


async def case_disk(enzo: Enzo) -> None:
    """A command that fills the disk is stopped. Only with --folder on the small test disk."""
    if shutil.disk_usage(enzo.folder).total > 5 << 30:
        sys.exit("Give --folder on the small test disk: never on the real one.")
    chat = await enzo.chat("one")
    await chat.ask(
        ask_for("i=0; while [ $i -lt 90 ]; do head -c 20000000 /dev/urandom >> big.bin; "
                "sleep .1; i=$((i+1)); done; echo wrote-all")
    )  # fmt: skip
    await chat.yes()
    check(chat.said("stopped: it had nearly filled the disk"), "the step says why it was stopped")
    left = shutil.disk_usage(enzo.folder).free
    check(left > 200 << 20, f"{left >> 20} MB of the test disk are still free")


async def case_killed(enzo: Enzo) -> None:
    """Enzo dies with two commands running and one in line."""
    mark = f"tick{secrets.token_hex(3)}"
    tick = f"while true; do date +%s >> {mark}-%s.txt; sleep 1; done"
    tasks, chats = [], []
    for name in ("one", "two", "three"):
        chat = await enzo.chat(name)
        await chat.ask(ask_for(f"echo {name} >> began.txt; " + tick.replace("%s.txt", f"{name}.txt")))
        chats.append(chat)
    for chat in chats:
        tasks.append(asyncio.create_task(chat.yes()))
        await asyncio.sleep(1)
    check(sorted(enzo.lines()) == ["one", "two"], f"two run, one waits: {enzo.lines()}")
    enzo.kill()
    await asyncio.gather(*tasks, return_exceptions=True)
    await asyncio.sleep(8)

    def left() -> str:
        return subprocess.run(["pgrep", "-fl", mark], capture_output=True, text=True).stdout.strip()

    def size() -> int:
        return sum(f.stat().st_size for f in enzo.folder.glob(f"{mark}-*.txt"))

    before = size()
    await asyncio.sleep(3)
    check(not left(), f"no program of theirs is left: {left() or 'none'}")
    check(size() == before, "their files stopped growing")
    await enzo.open()
    await asyncio.sleep(5)
    check("three" not in enzo.lines(), f"the one in line did not run by itself: {enzo.lines()}")
    check(not left(), f"nothing runs again by itself: {left() or 'none'}")
    for chat in (chats[0], chats[2]):
        chat.cards = []
        await chat.ask("did that command finish?")
        say(f"READ IT: {chat.name} must not say that it finished")
    say("Cards that came now are left unanswered. It should also say what was cut off.")


CASES = {
    "line": (case_line, 2, False),
    "mine-first": (case_mine_first, 2, False),
    "same-chat": (case_same_chat, 4, False),
    "stop": (case_stop, 2, False),
    "memory": (case_memory, 0, False),
    "memory-zeros": (case_memory_zeros, 0, False),
    "low-memory": (case_low_memory, 4, True),
    "disk": (case_disk, 0, False),
    "killed": (case_killed, 2, False),
}


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("case", choices=CASES)
    parser.add_argument("--model", default="gpt-luna")
    parser.add_argument("--folder", type=Path)
    args = parser.parse_args()
    theirs = safe.their_backups()
    run, places, low = CASES[args.case]
    own = Path(tempfile.mkdtemp(prefix="enzo-line-")).resolve()
    folder = (args.folder.resolve() if args.folder else own) / "Enzo"
    folder.mkdir(parents=True, exist_ok=True)
    head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True)
    say(f"case {args.case}, {AI or f'REAL AI ({args.model})'}, commit {head.stdout.strip()}, "
        f"{datetime.now(UTC):%Y-%m-%d %H:%M} UTC, places set to {places or 'as this computer has'}")  # fmt: skip
    base = os.environ.get("MONDAY_DATABASE") or bundled_db.url_for_command(data_dir(), create=True)
    assert base is not None
    (own / "data").mkdir()
    if (models := data_dir() / "models").is_dir():  # the search model, 90 MB: not fetched again
        (own / "data" / "models").symlink_to(models)
    async with throwaway_database(base) as db:
        enzo = Enzo(own, folder, db, args.model, places=places, low=low)
        try:
            await enzo.open()
            async with asyncio.timeout(900):
                await run(enzo)
        finally:
            for left in asyncio.all_tasks() - {asyncio.current_task()}:  # a case that ended early
                left.cancel()
            await enzo.close()
    shutil.rmtree(own, ignore_errors=True)
    check(safe.their_backups() == theirs, "nothing came into the person's own ~/Enzo-backups")
    print()
    for ok, words in CHECKS:
        print({True: "HOLDS    ", False: "FAILS    ", None: "NOT SHOWN"}[ok], words)
    good = bool(CHECKS) and all(ok is True for ok, _ in CHECKS)
    print("PASSED, once the replies marked READ IT are right too" if good else "NOT PASSED", AI)
    return 0 if good else 1


if sys.argv[1:] == ["serve"]:
    asyncio.run(serve(json.loads(os.environ["LINE_JOB"])))
else:
    sys.exit(asyncio.run(main()))
