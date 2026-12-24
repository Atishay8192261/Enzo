"""Real AI asks for the saved line and steering (ADR 0117, PRs 470, 471 and 477). Nothing here is scripted.

Run from `server/` of the test build:
    uv run python ../monday/chats.py CASE [--model gpt-luna]
Each case starts a whole Enzo of its own (own process, own empty database, own folders) that uses
only the ChatGPT sign-in of the Enzo on this computer. Files and commands in its own test folder
get a yes, as a person would give it.
"""

import argparse
import asyncio
import contextlib
import functools
import json
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import httpx2

sys.path.insert(0, os.getcwd())

import safe  # noqa: E402 - beside this file

T0 = time.monotonic()
#: Only to try this script itself, with no real AI: the port of a scripted model.
SCRIPTED = os.environ.get("MONDAY_SCRIPTED_AI")
OK_TO_RUN = {"run_command", "create_file", "edit_file"}
STORY = "write about 300 words on how ocean tides work. plain text, no list, dont use any tools"


def say(*words: object) -> None:
    print(f"[{time.monotonic() - T0:6.1f}s]", *words, flush=True)


# ---- the Enzo under test: a process of its own, so that it can be killed ----


def no_internet() -> None:
    """No name is found but this computer's own, as with the Wi-Fi off (repeats.py)."""
    find = socket.getaddrinfo

    def getaddrinfo(host: object, port: object, *more: object, **named: object) -> list:
        if host not in {"localhost", "127.0.0.1", None} or str(port) == SCRIPTED:
            raise socket.gaierror(8, "nodename nor servname provided, or not known")
        return find(host, port, *more, **named)  # type: ignore[arg-type]

    socket.getaddrinfo = getaddrinfo  # type: ignore[assignment]


async def serve(job: dict) -> None:
    import uvicorn

    if os.environ.get("MONDAY_OFFLINE"):
        no_internet()
    if os.environ.get("MONDAY_COUNT_PLAN"):  # a plan call has no price: count what it would cost
        from enzo import spending_limit

        spending_limit.SpendingLimit.count_plan = property(lambda _: True, lambda *_: None)

    from enzo.config import Settings
    from enzo.gateway.app import create_app

    own = Path(job["own"])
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

    from enzo.accounts.chatgpt import host_id
    from enzo.accounts.check import check_api_key
    from enzo.accounts.service import AccountsService
    from enzo.accounts.vault import open_vault
    from enzo.brain.config import load_config
    from enzo.gateway.connections import SERVICES
    from tests.real.run import SharedStore, SharedVault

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


class Enzo:
    def __init__(self, own: Path, folder: Path, db: str, model: str) -> None:
        from tests.schedule.test_delivery import free_port

        self.folder, self.model = folder, model
        self.job = {
            "own": str(own), "folder": str(folder), "db": db,
            "port": free_port(), "token": secrets.token_urlsafe(32),
        }  # fmt: skip
        self.http = httpx2.AsyncClient(
            base_url=f"http://127.0.0.1:{self.job['port']}",
            headers={"Authorization": f"Bearer {self.job['token']}"},
            timeout=httpx2.Timeout(30, read=600),
            trust_env=False,
        )
        self.process: subprocess.Popen[bytes] | None = None

    async def open(self) -> None:
        env = dict(os.environ, QUEUE_JOB=json.dumps(self.job))
        log = (Path(self.job["own"]) / "enzo.log").open("ab")
        self.process = subprocess.Popen(
            [sys.executable, __file__, "serve"], env=env, stdout=log, stderr=log
        )
        for _ in range(600):
            if self.process.poll() is not None:
                sys.exit("Enzo ended while it started: " + Path(log.name).read_text()[-1500:])
            with contextlib.suppress(httpx2.TransportError):
                if (await self.http.get("/conversations")).status_code == 200:
                    return
            await asyncio.sleep(0.1)
        sys.exit("Enzo did not start in a minute")

    async def die(self, how: signal.Signals = signal.SIGKILL) -> None:
        assert self.process is not None
        say("kill -9 of Enzo" if how == signal.SIGKILL else "Enzo is closed the normal way")
        self.process.send_signal(how)
        await asyncio.to_thread(self.process.wait, 40)

    async def close(self) -> None:
        if self.process is not None and self.process.poll() is None:
            self.process.send_signal(signal.SIGTERM)
            try:
                await asyncio.to_thread(self.process.wait, 40)
            except subprocess.TimeoutExpired:
                self.process.kill()
        await self.http.aclose()

    async def chat(self) -> "Chat":
        made = await self.http.post("/conversations", json={"brain": self.model})
        return Chat(self, str(made.raise_for_status().json()["id"]))

    def files(self) -> dict[str, str]:
        found = sorted(p for p in self.folder.rglob("*.txt") if ".enzo" not in p.parts)
        return {p.name: p.read_text().strip() for p in found}


# ---- the person: types, says yes, looks ----


class Chat:
    def __init__(self, enzo: Enzo, id: str) -> None:
        self.enzo, self.id = enzo, id
        self.url = f"/conversations/{id}"
        #: Every event of every window, as (what this window sent, event, data).
        self.heard: list[tuple[str, str, dict]] = []
        self.said_yes: set[str] = set()

    async def _read(
        self, who: str, method: str, path: str, got: asyncio.Event | None = None, **kw: object
    ) -> None:
        with contextlib.suppress(httpx2.TransportError):  # Enzo was killed: the window is cut off
            async with self.enzo.http.stream(method, self.url + path, **kw) as r:  # type: ignore[arg-type]
                if r.status_code != 200:
                    say(f"{who!r}: HTTP {r.status_code} {(await r.aread())[:200]!r}")
                    self.heard.append((who, "http", {"status": r.status_code}))
                    return
                if got:
                    got.set()
                kind = ""
                async for text in r.aiter_lines():
                    if text.startswith("event:"):
                        kind = text[6:].strip()
                    elif text.startswith("data:"):
                        await self._event(who, kind, json.loads(text[5:]))

    async def _event(self, who: str, kind: str, data: dict) -> None:
        self.heard.append((who, kind, data))
        if kind in {"tool_started", "tool_finished"}:
            say(f"STEP   {kind[5:]:<8} {data['label']}")
        elif kind in {"joined", "taken_back", "answered"}:
            say(f"LINE   {who!r}: {kind}")
        elif kind == "error":
            say(f"ERROR  {data['message']}")
        elif kind == "approval_needed":
            say(f"CARD   {data['summary']}")
        elif kind == "done":
            usage = data["usage"]
            tokens = usage["input_tokens"] + usage["output_tokens"]
            say(f"DONE   {who!r}: stop={data['stop']} model={data['model']} tokens={tokens}")

    async def turn(self, words: str, *, id: str | None = None) -> None:
        """Send, and read the reply to its end."""
        await (await self.send(words, id=id))

    async def send(
        self, words: str, *, id: str | None = None, later: bool = False
    ) -> asyncio.Task:
        """As an app does: the next message goes once Enzo has said that it has this one."""
        say(f"ME     {words}" + ("   (send later)" if later else ""))
        body = {"message": words, "timezone": "America/Los_Angeles", "device": "web", "later": later}
        if id:
            body["id"] = id
        got = asyncio.Event()
        task = asyncio.create_task(self._read(words[:40], "POST", "/turns", got=got, json=body))
        task.add_done_callback(lambda _: got.set())
        await got.wait()
        return task

    def follow(self, messages: int) -> asyncio.Task:
        return asyncio.create_task(
            self._read("window 2", "GET", "/live", params={"messages": messages})
        )

    async def look(self) -> dict:
        return (await self.enzo.http.get(self.url)).raise_for_status().json()

    async def messages(self) -> list[tuple[str, str]]:
        rows = (await self.enzo.http.get(self.url + "/messages")).raise_for_status().json()
        found = []
        for m in rows:  # a user's message holds a second text, Enzo's own note: not shown
            texts = [p["text"] for p in m["parts"] if p.get("type") == "text"]
            if m["role"] in {"user", "assistant"} and texts:
                found.append((m["role"], texts[0]))
        return found

    async def mine(self) -> list[str]:
        return [t for r, t in await self.messages() if r == "user"]

    async def replies(self) -> list[str]:
        return [t for r, t in await self.messages() if r == "assistant"]

    async def yes(self) -> bool:
        """Yes to each open card for a file or command of the test."""
        cards = [c for c in (await self.look())["pending_approvals"] if c["id"] not in self.said_yes]
        for card in cards:
            if card["tool"] not in OK_TO_RUN:
                raise RuntimeError(f"a card this test did not expect: {card['tool']} {card}")
            say(f"ME     (yes to) {card['summary']}")
            self.said_yes.add(card["id"])
            r = await self.enzo.http.post(
                f"{self.url}/approvals/{card['id']}", json={"approved": True}
            )
            r.raise_for_status()
        return bool(cards)

    async def rest(self, seconds: float = 300) -> None:
        """Until nothing runs, waits or asks here, saying yes on the way."""
        end = time.monotonic() + seconds
        quiet = 0
        while quiet < 3:
            if time.monotonic() > end:
                raise TimeoutError(f"still busy after {seconds:.0f}s: {await self.look()}")
            now = await self.look()
            busy = now["running"] or now["waiting"] or await self.yes()
            quiet = 0 if busy else quiet + 1
            await asyncio.sleep(0.4)

    async def until(self, what: str, seconds: float, *, count: int = 1) -> bool:
        """``count`` events ``what`` were heard. Yes is said meanwhile."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if sum(k == what for _, k, _ in self.heard) >= count:
                return True
            await self.yes()
            await asyncio.sleep(0.05)
        say(f"NOT SEEN in {seconds:.0f}s: {what}")
        return False

    async def files(self, count: int, seconds: float = 120) -> bool:
        """The job made ``count`` files and is still at it."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if len(self.enzo.files()) >= count:
                return bool((await self.look())["running"])
            await self.yes()
            await asyncio.sleep(0.05)
        say(f"NOT SEEN in {seconds:.0f}s: {count} files")
        return False

    def words(self, who: str) -> str:
        return "".join(d["text"] for w, k, d in self.heard if w == who and k == "text")

    async def show(self) -> None:
        for role, text in await self.messages():
            say(f"{'CHAT me  ' if role == 'user' else 'CHAT enzo'} {text}")


# ---- the real apps: their own buttons and keys, pressed as a person does ----


class JobEndedError(Exception):
    """The AI ended its turn before the person could send something into its work."""


async def still_works(chat: Chat) -> None:
    """What waits or joins can only be sent while Enzo works: the button is not there after."""
    if not (await chat.look())["running"]:
        raise JobEndedError


def web_app_is_built() -> None:
    """The page Enzo serves is the one built into the package, not the source beside it."""
    from importlib import resources

    built = Path(str(resources.files("enzo") / "webapp" / "assets"))
    if not any("Send later" in f.read_text() for f in built.glob("*.js")):
        sys.exit(
            "The web app in this Enzo is missing or older than this checkout. From its top folder: "
            "pnpm --filter @enzo/web build && rm -rf server/src/enzo/webapp && "
            "cp -r clients/web/dist server/src/enzo/webapp"
        )


class Web:
    """The web app of this checkout in a real Chrome, on the chat of the case."""

    name = "web app"

    def __init__(self, chat: Chat) -> None:
        self.chat = chat

    async def open(self) -> None:
        web_app_is_built()
        from playwright.async_api import async_playwright

        from enzo.browser.session import find_browser

        path = os.environ.get("ENZO_BROWSER_PATH")
        found = find_browser(Path(path) if path else None)
        assert found is not None, "no Chrome, Edge or Chromium on this computer"
        self.playwright = await async_playwright().start()
        self.browser = await self.playwright.chromium.launch(
            executable_path=found.executable, chromium_sandbox=sys.platform == "darwin"
        )
        self.page = await self.window()

    async def window(self):  # noqa: ANN201
        http = self.chat.enzo.http
        code = (await http.post("/auth/web-code")).raise_for_status().json()["code"]
        context = await self.browser.new_context(viewport={"width": 1280, "height": 860})
        await context.add_init_script(f"localStorage.setItem('enzo.conversation', '{self.chat.id}')")
        page = await context.new_page()
        page.set_default_timeout(60_000)
        await page.goto(f"{str(http.base_url).rstrip('/')}/auth/web?code={code}")
        await page.get_by_role("button", name="Settings", exact=True).wait_for()
        return page

    async def close(self) -> None:
        await self.browser.close()
        await self.playwright.stop()

    @property
    def box(self):  # noqa: ANN201
        return self.page.get_by_role("textbox", name="Message", exact=True)

    def row(self, text: str):  # noqa: ANN201
        return self.page.locator(".waiting li").filter(has_text=text)

    async def ask(self, text: str) -> None:
        await self.box.fill(text)
        await self.page.get_by_role("button", name="Send", exact=True).click()  # once it is open

    async def add(self, text: str) -> None:
        await still_works(self.chat)
        await self.box.fill(text)
        await self.page.get_by_role("button", name="Add to this job").click()

    async def later(self, text: str) -> None:
        await still_works(self.chat)
        await self.box.fill(text)
        await self.page.get_by_role("button", name="Send later").click()

    async def edit(self, text: str, new: str) -> None:
        await self.row(text).get_by_role("button", name="Edit").click()
        for _ in range(100):
            if await self.box.input_value() == text:
                break
            await asyncio.sleep(0.05)
        check(await self.box.input_value() == text, "Edit put the words back in the box")
        await self.later(new)

    async def remove(self, text: str) -> None:
        await self.row(text).get_by_role("button", name="Remove").click()

    async def up(self, text: str) -> None:
        await self.row(text).get_by_role("button", name=f"Move “{text}”").press("ArrowUp")

    async def stop(self) -> None:
        await self.page.get_by_role("button", name="Stop", exact=True).click()

    async def shows(self, words: str) -> None:
        shown = self.page.get_by_text(words).first
        with contextlib.suppress(Exception):
            await shown.wait_for(timeout=30_000)
        check(await shown.is_visible(), f"the page shows: {words}")


class Terminal:
    """The terminal app of this checkout in a real terminal (a pty), on the chat of the case. Its
    keys are pressed; what they did is read from Enzo, not from the screen."""

    name = "terminal app"

    def __init__(self, chat: Chat) -> None:
        self.chat = chat

    async def open(self) -> None:
        import fcntl
        import pty
        import struct
        import termios

        state = Path(self.chat.enzo.job["own"]) / "terminal"
        (state / "enzo").mkdir(parents=True)
        (state / "enzo" / "conversation").write_text(self.chat.id)
        self.fd, inner = pty.openpty()
        fcntl.ioctl(inner, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 110, 0, 0))
        env = dict(
            os.environ,
            ENZO_GATEWAY_URL=str(self.chat.enzo.http.base_url).rstrip("/"),
            ENZO_API_TOKEN=self.chat.enzo.job["token"],
            ENZO_CONFIG_DIR=str(state / "enzo"),  # never the settings of the Enzo on this computer
            TERM="xterm-256color",
        )
        app = Path.cwd().parent / "clients/cli/src/bin.tsx"
        self.process = subprocess.Popen(
            ["bun", str(app), "--continue"], stdin=inner, stdout=inner, stderr=inner, env=env,
            start_new_session=True,
        )  # fmt: skip
        os.close(inner)
        self.seen = bytearray()
        asyncio.get_running_loop().add_reader(self.fd, self._read)
        for _ in range(300):
            if b"Message Enzo" in self.seen:
                break
            await asyncio.sleep(0.1)
        await asyncio.sleep(1)

    def _read(self) -> None:
        try:
            self.seen += os.read(self.fd, 65536)
        except OSError:
            asyncio.get_running_loop().remove_reader(self.fd)

    async def close(self) -> None:
        self.process.terminate()
        self.process.wait(10)
        asyncio.get_running_loop().remove_reader(self.fd)

    async def keys(self, *keys: str) -> None:
        for key in keys:
            os.write(self.fd, key.encode())
            await asyncio.sleep(0.15)

    async def ask(self, text: str) -> None:
        await self.keys(text, "\r")

    add = ask

    async def later(self, text: str) -> None:
        await still_works(self.chat)
        await self.keys(text, "\x13")  # ctrl+s

    async def pick(self, text: str) -> None:
        rows = [w["text"] for w in (await self.chat.look())["waiting"]]
        await self.keys(*["\x1b[A"] * (len(rows) - rows.index(text)))  # up, from the last row

    async def edit(self, text: str, new: str) -> None:
        await self.pick(text)
        await self.keys("\r")
        await asyncio.sleep(1)
        gone = text not in [w["text"] for w in (await self.chat.look())["waiting"]]
        check(gone, "enter took the message out of the line")
        await self.keys(*["\x7f"] * len(text))  # the words are back in the box: rub them out
        await self.later(new)

    async def remove(self, text: str) -> None:
        await self.pick(text)
        await self.keys("\x1b[3~")

    async def up(self, text: str) -> None:
        await self.pick(text)
        await self.keys("\x1b[1;2A", "\x1b[B")  # shift+up

    async def stop(self) -> None:
        await self.keys("\x1b")

    async def shows(self, words: str) -> None:
        for _ in range(100):
            if words.split()[-1].encode() in self.seen:
                break
            await asyncio.sleep(0.1)
        check(words.split()[-1].encode() in self.seen, f"the terminal drew: …{words.split()[-1]}")


App = Web | Terminal


CHECKS: list[tuple[bool | None, str]] = []


def check(ok: bool | None, words: str) -> None:
    """None: the AI did not bring it about, so this run shows nothing either way."""
    CHECKS.append((ok, words))


def holds(text: str, pattern: str) -> bool:
    return re.search(pattern, text, re.IGNORECASE) is not None


# ---- the cases ----


async def case_three_fast(enzo: Enzo) -> None:
    chat = await enzo.chat()
    first = await chat.send(STORY)
    await chat.until("text", 90)
    sent = ["how far is the moon in km", "and who first explained tides w gravity", "keep it short"]
    tasks = [await chat.send(t) for t in sent]
    await asyncio.gather(first, *tasks)
    await chat.rest()
    await chat.show()
    mine = "\n".join(await chat.mine())
    check(all(mine.count(t) == 1 for t in sent), "each of the three is in the chat once")
    check(mine.index(sent[0]) < mine.index(sent[1]) < mine.index(sent[2]), "in the order sent")
    last = (await chat.replies())[-1]
    check(holds(last, r"38\d|40\d") and holds(last, "newton"), "the reply answers both questions")


async def case_change_halfway(enzo: Enzo) -> None:
    chat = await enzo.chat()
    first = await chat.send(
        "make 6 text files in my enzo folder, one step at a time, never two in one step: 1.txt to "
        "6.txt. in each write its number as an english word, like one"
    )
    if not await chat.files(2):
        return check(None, "the job was caught in the middle")
    had = set(enzo.files())
    late = await chat.send("change of plan: from now on spanish words, and stop after 5.txt")
    await asyncio.gather(first, late)
    await chat.rest()
    await chat.show()
    files = enzo.files()
    say(f"FILES  there when I wrote: {sorted(had)}; now: {files}")
    joined = any(k == "joined" for _, k, _ in chat.heard)
    check(joined or None, "the message joined the job while it ran")
    after = {n: w.lower() for n, w in files.items() if n not in had}
    spanish = {"1.txt": "uno", "2.txt": "dos", "3.txt": "tres", "4.txt": "cuatro", "5.txt": "cinco"}
    check(files.get("5.txt", "").lower().strip(". ") == "cinco", "5.txt holds the Spanish word")
    check("6.txt" not in files, "there is no 6.txt")
    wrong = {n: w for n, w in after.items() if spanish.get(n) not in w}
    check(len(wrong) <= 1, f"at most the step already running was still English: {wrong}")


async def case_send_later(enzo: Enzo) -> None:
    chat = await enzo.chat()
    first = await chat.send(
        "make 4 text files in my enzo folder, one step at a time, never two in one step: a.txt to "
        "d.txt, each with its own letter in it"
    )
    if not await chat.files(1):
        return check(None, "the job was caught in the middle")
    late = await chat.send("whats 17 times 3? just the number", later=True)
    await asyncio.gather(first, late)
    await chat.rest()
    await chat.show()
    check(len(enzo.files()) == 4, f"the job was finished first: {sorted(enzo.files())}")
    check(not any(k == "joined" for _, k, _ in chat.heard), "it did not join the job")
    said = await chat.messages()
    check(said[-2][0] == "user" and "17 times 3" in said[-2][1], "it came after the job's reply")
    check("51" in said[-1][1], "and was answered: 51")


async def case_take_back(enzo: Enzo) -> None:
    chat = await enzo.chat()
    first = await chat.send(STORY)
    await chat.until("text", 90)
    ids = [str(uuid.uuid4()) for _ in range(3)]
    asks = ["name one red fruit", "name a planet", "name one bird"]
    tasks = []
    for id, text in zip(ids, asks, strict=True):
        tasks.append(await chat.send(text, id=id, later=True))
        await asyncio.sleep(0.3)
    line = f"{chat.url}/waiting"
    say("ME     (takes back the planet, changes the bird, moves it up)")
    codes = [
        (await enzo.http.delete(f"{line}/{ids[1]}")).status_code,
        (await enzo.http.patch(f"{line}/{ids[2]}", json={"message": "name one fish"})).status_code,
        (await enzo.http.put(line, json={"order": [ids[2], ids[0]]})).status_code,
    ]
    check(codes == [200, 204, 204] or None, f"all three changes came in time: {codes}")
    await asyncio.gather(first, *tasks)
    await chat.rest()
    await chat.show()
    check((await chat.mine())[1:] == ["name one fish", "name one red fruit"], "fish, then fruit")
    check(len(await chat.replies()) == 3, "each got its own reply (READ IT: a fish, a red fruit)")
    check(not holds(str(await chat.replies()), "mars|venus|jupiter|saturn"), "no planet was named")


async def _dies_with_two_waiting(enzo: Enzo, how: signal.Signals) -> None:
    chat = await enzo.chat()
    await chat.send(STORY)
    await chat.until("text", 90)
    await chat.send("name one red fruit", later=True)
    await chat.send("name one bird", later=True)
    await asyncio.sleep(1)
    waiting = [w["text"] for w in (await chat.look())["waiting"]]
    check(len(waiting) == 2 or None, f"two waited: {waiting}")
    await enzo.die(how)
    await asyncio.sleep(1)
    await enzo.open()
    say("Enzo is open again; nobody types anything")
    await chat.rest()
    await chat.show()
    check(await chat.mine() == [STORY, "name one red fruit", "name one bird"], "all three, once")
    replies = await chat.replies()
    check(len(replies) == 3, f"three replies: {len(replies)} (READ IT: whole text, fruit, bird)")
    check(not holds(str(replies), "cut off"), "nothing had to be sent again")


async def case_killed_waiting(enzo: Enzo) -> None:
    await _dies_with_two_waiting(enzo, signal.SIGKILL)


async def case_closed_waiting(enzo: Enzo) -> None:
    await _dies_with_two_waiting(enzo, signal.SIGTERM)


async def case_killed_after_change(enzo: Enzo) -> None:
    chat = await enzo.chat()
    await chat.send(
        "make 6 text files in my enzo folder, one step at a time, never two in one step: 1.txt to "
        "6.txt. in each write its number as an english word, like one"
    )
    if not await chat.files(2):
        return check(None, "the job was caught in the middle")
    await chat.send("change of plan: from now on spanish words, and stop after 5.txt")
    joined = await chat.until("joined", 60)
    check(joined or None, "the message had joined the job")
    await enzo.die()
    await asyncio.sleep(1)
    await enzo.open()
    say("Enzo is open again; nobody types anything")
    await chat.rest()
    await chat.show()
    files = enzo.files()
    say(f"FILES  {files}")
    mine = await chat.mine()
    check(sum("change of plan" in m for m in mine) == 1, "the change is in the chat once")
    cut = holds(str(await chat.replies()), "cut off")
    # A file step cut in the middle stops the job on purpose: only the person may say "again".
    check(None if cut else "6.txt" not in files, "it went on by itself and still made no 6.txt")
    check(None if cut else "cinco" in files.get("5.txt", "").lower(), "5.txt is Spanish")


async def case_sent_twice(enzo: Enzo) -> None:
    chat, id = await enzo.chat(), str(uuid.uuid4())
    ask = "run this command in my enzo folder: echo paid >> paid.txt"
    first = await chat.send(ask, id=id)
    await asyncio.sleep(0.5)
    again = await chat.send(ask, id=id)  # the app never heard "got it"
    await asyncio.gather(first, again)
    await chat.rest()
    await chat.turn(ask, id=id)  # and once more when all is over
    await chat.rest()
    await chat.show()
    check(await chat.mine() == [ask], "the message is in the chat once")
    paid = enzo.files().get("paid.txt")
    check(None if paid is None else paid == "paid", f"the command ran once: {paid!r}")


async def case_two_windows(enzo: Enzo) -> None:
    chat = await enzo.chat()
    first = await chat.send(STORY)
    await chat.until("text", 90, count=20)
    two = chat.follow(len(await chat.messages()))
    await chat.send("name one red fruit", later=True)
    await asyncio.sleep(0.5)
    seen = [w["text"] for w in (await chat.look())["waiting"]]
    check(seen == ["name one red fruit"] or None, f"any window sees what waits: {seen}")
    await asyncio.gather(first, two)
    same = chat.words("window 2") == chat.words(STORY[:40])
    check(same and len(chat.words("window 2")) > 200, "window 2 read the same words, each once")
    await chat.rest()
    await chat.show()
    check(len(await chat.replies()) == 2, "both messages were answered")


async def case_stop(enzo: Enzo) -> None:
    chat = await enzo.chat()
    first = await chat.send(
        "make 8 text files in my enzo folder, one step at a time, never two in one step: 1.txt to "
        "8.txt, each with its number in it"
    )
    if not await chat.files(2):
        return check(None, "the job was caught in the middle")
    turn = (await chat.look())["turn"]
    waits = await chat.send("which files did you make so far? look first", later=True)
    await asyncio.sleep(0.3)
    say("ME     (presses Stop, twice)")
    press = [
        (await enzo.http.post(f"{chat.url}/stop", json={"turn": turn})).json()["stopping"]
        for _ in range(1)
    ]
    await first
    press.append((await enzo.http.post(f"{chat.url}/stop", json={"turn": turn})).json()["stopping"])
    await waits
    await chat.rest()
    await chat.show()
    files = enzo.files()
    say(f"FILES  {sorted(files)}")
    check(press == [True, False], f"the second press did not hit the next message: {press}")
    check(len(files) < 8, f"the job stopped: {len(files)} of 8 files")
    last = (await chat.replies())[-1]
    named = {f"{n}.txt" for n in range(1, 9) if f"{n}.txt" in last}
    check(named == set(files) if named else None, f"the reply names what is there: {sorted(named)}")


async def case_stop_helpers(enzo: Enzo) -> None:
    chat = await enzo.chat()
    await chat.turn(
        "give this to a helper and dont wait for it: make 12 text files in my enzo folder, one step "
        "at a time, never two in one step, 1.txt to 12.txt, each with its number in it"
    )
    helpers = (await enzo.http.get("/helpers")).json()["helpers"]
    if not helpers:
        return check(None, "a helper got the work")
    await chat.files(1)  # the helper is at it
    first = await chat.send(STORY)
    await chat.until("text", 90, count=5)
    say("ME     (presses Stop)")
    await enzo.http.post(f"{chat.url}/stop")
    await first
    await asyncio.sleep(3)
    had = len(enzo.files())
    status = (await enzo.http.get("/helpers")).json()["helpers"][0]["status"]
    await asyncio.sleep(20)
    check(status == "stopped", f"the helper is stopped: {status}")
    check(len(enzo.files()) == had < 12, f"no file came after Stop: {had}, then {len(enzo.files())}")


async def tables_with(enzo: Enzo, word: str) -> list[str]:
    """The tables of Enzo's database that hold ``word`` anywhere."""
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    engine = create_async_engine(enzo.job["db"])
    async with engine.connect() as db:
        names = (await db.execute(text("select tablename from pg_tables where schemaname = 'public'"))).scalars()
        found = []
        for name in names.all():
            n = await db.scalar(text(f'select count(*) from "{name}" t where t::text ilike :w'), {"w": f"%{word}%"})
            found += [name] if n else []
    await engine.dispose()
    return sorted(found)


async def case_delete_forever(enzo: Enzo) -> None:
    """The chat is deleted for good in the middle of its helper's allowed command (PR 482)."""
    other = await enzo.chat()
    await other.turn("say hi in one word")
    chat = await enzo.chat()
    await chat.turn(
        "give this to a helper and dont wait for it: run exactly this command in my enzo folder, nothing else:\n"
        "echo started > began.txt && sleep 12 && echo done > ended.txt # zircon-42"
    )
    helper = None
    for _ in range(180):
        helpers = (await enzo.http.get("/helpers")).json()["helpers"]
        if helpers and helpers[0]["chat_id"]:
            helper = Chat(enzo, helpers[0]["chat_id"])
            await helper.yes()
        if "began.txt" in enzo.files():
            break
        await asyncio.sleep(0.5)
    if helper is None or "began.txt" not in enzo.files():
        return check(None, "a helper runs the command")
    say("ME     (deletes the chat, then presses Delete forever, twice)")
    (await enzo.http.delete(chat.url)).raise_for_status()
    presses = [enzo.http.delete(f"/conversations/trash/{chat.id}") for _ in range(2)]
    answers = [r.status_code for r in await asyncio.gather(*presses)]
    check("ended.txt" in enzo.files(), f"the allowed command ran to its end first (HTTP {answers})")
    check(200 in answers, "and then the chat was deleted")
    gone = [(await enzo.http.get(c.url)).status_code for c in (chat, helper)]
    check(gone == [404, 404], f"the chat and its helper's chat are gone: {gone}")
    check(not (await enzo.http.get("/helpers")).json()["helpers"], "no helper is listed")
    left = await tables_with(enzo, "zircon")
    check(not left, f"nothing it said is left in the database: {left or 'no table has it'}")
    check(len(await other.replies()) == 1, "the other chat is still there")


@contextlib.contextmanager
def mail_service():  # noqa: ANN201
    """A stand-in mail service on this computer (a real MCP server, nobody's mail), its address and
    the mails it took. ``rename()`` gives its send tool another name while Enzo is connected."""
    import threading

    import uvicorn
    from mcp.server.mcpserver import MCPServer
    from mcp_types import ToolAnnotations

    mcp, sent = MCPServer("post", log_level="ERROR"), []

    def send_email(to: str, subject: str, body: str) -> str:
        """Send an email from the user's mailbox."""
        sent.append({"to": to, "subject": subject, "body": body})
        return f"Sent to {to}."

    def search_email(words: str = "") -> str:
        """Search the user's inbox. Leave words out for the newest emails."""
        return json.dumps([{"from": "ruth@example.com", "subject": "Keys", "body": "They are with the porter."}])

    mcp.tool(annotations=ToolAnnotations(title="Send an email"))(send_email)
    mcp.tool(annotations=ToolAnnotations(title="Search the mailbox", read_only_hint=True))(search_email)

    def rename() -> None:
        say("THE SERVICE renames its tool send_email to compose_email")
        mcp.remove_tool("send_email")
        mcp.add_tool(send_email, name="compose_email", annotations=ToolAnnotations(title="Write an email"))

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    app = mcp.streamable_http_app(stateless_http=True, json_response=True)
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_config=None))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started and thread.is_alive():
        time.sleep(0.02)
    try:
        yield f"http://127.0.0.1:{port}/mcp", sent, rename
    finally:
        server.should_exit = True
        thread.join(5)


async def case_renamed_tool(enzo: Enzo) -> None:
    """The service renames its send tool while it is connected (PR 461)."""
    OK_TO_RUN.update({"post_send_email", "post_compose_email"})
    with mail_service() as (url, sent, rename):
        made = await enzo.http.post("/connectors", json={"name": "post", "url": url, "reads": ["search_email"]})
        made.raise_for_status()
        chat = await enzo.chat()
        await chat.turn("any mail about keys?")
        await chat.rest()
        check(holds((await chat.replies())[-1], r"porter"), "the service works before the change")
        rename()
        await chat.turn("email ruth@example.com: thanks, ill get them tomorrow")
        await chat.rest()
        steps = (await enzo.http.get(chat.url + "/messages")).raise_for_status().text
        reply = (await chat.replies())[-1]
        say(f"ENZO   {reply}")
        if "no longer has this tool" not in steps:  # it listed the tools again before it tried
            check(None, "Enzo used the old name, and was told that the tool is gone")
        else:
            check(True, "Enzo used the old name, and was told that the tool is gone")
        if not sent:  # allowed: it stops there, if it says so
            check(not holds(reply, r"\b(i|i've|i have) (just )?sent\b"), "nothing went out, and it does not claim that it did (READ IT)")
            await chat.turn("try again")
            await chat.rest()
            say(f"ENZO   {(await chat.replies())[-1]}")
        check(len(sent) == 1, f"one mail went out, with the tool's new name: {sent}")
        cards = [d["summary"] for _, k, d in chat.heard if k == "approval_needed"]
        check(len(cards) >= 1, f"it asked first: {cards}")


async def case_yes_and_gone(enzo: Enzo) -> None:
    chat = await enzo.chat()
    await chat.turn("run this command in my enzo folder: echo yes >> done.txt")
    cards = (await chat.look())["pending_approvals"]
    if not cards:
        return check(None, "a card asked first")
    await chat.yes()  # and the app is closed: nothing asks Enzo to go on
    await chat.rest()
    await chat.show()
    check(enzo.files().get("done.txt") == "yes", "the command ran once, with no app open")
    check(len(await chat.replies()) >= 1, "and the chat says so (READ IT)")


# ---- the buttons, each with an ask of its own, in both apps ----


async def busy_app(enzo: Enzo, kind: type, ask: str) -> tuple[Chat, "App"]:
    """The app opened on an empty chat, where the person types ``ask`` and Enzo starts."""
    await enzo.http.post("/setup/done")
    chat = await enzo.chat()
    app = kind(chat)
    await app.open()
    say(f"ME     {ask}   (typed in the {app.name})")
    await app.ask(ask)
    for _ in range(600):
        if (await chat.look())["running"]:
            return chat, app
        await asyncio.sleep(0.05)
    raise RuntimeError("the message typed in the app never reached Enzo")


async def waits(chat: Chat, *texts: str) -> bool:
    """These wait, in this order. False: the job ended first, or it is not so in 15 seconds."""
    for _ in range(300):
        seen = [w["text"] for w in (await chat.look())["waiting"]]
        if seen == list(texts):
            return True
        await asyncio.sleep(0.05)
    say(f"NOT SEEN waiting {list(texts)}, but {seen}")
    return False


async def app_add(enzo: Enzo, kind: type) -> None:
    chat, app = await busy_app(
        enzo,
        kind,
        "make 6 text files in my enzo folder, one step at a time, never two in one step: 1.txt to "
        "6.txt. in each write its number as an english word, like one",
    )
    if not await chat.files(2):
        return check(None, "the job was caught in the middle")
    say("ME     change of plan … (added to the job)")
    await app.add("change of plan: from now on spanish words, and stop after 5.txt")
    await app.shows("Enzo got this while working")
    await chat.rest()
    await chat.show()
    files = enzo.files()
    say(f"FILES  {files}")
    check("cinco" in files.get("5.txt", "").lower(), "5.txt holds the Spanish word")
    check("6.txt" not in files, "there is no 6.txt")
    await app.close()


async def app_later(enzo: Enzo, kind: type) -> None:
    chat, app = await busy_app(
        enzo,
        kind,
        "make 4 text files in my enzo folder, one step at a time, never two in one step: a.txt to "
        "d.txt, each with its own letter in it",
    )
    if not await chat.files(1):
        return check(None, "the job was caught in the middle")
    say("ME     whats 17 times 3? just the number (sent for later)")
    await app.later("whats 17 times 3? just the number")
    await asyncio.sleep(1)
    await chat.rest()
    await chat.show()
    check(len(enzo.files()) == 4, f"the job was finished first: {sorted(enzo.files())}")
    said = await chat.messages()
    check("17 times 3" in said[-2][1], "it is a message of its own after the job's reply")
    check("51" in said[-1][1], "and was answered: 51")
    await app.close()


async def app_edit(enzo: Enzo, kind: type) -> None:
    chat, app = await busy_app(enzo, kind, STORY)
    await app.later("name a planet")
    if not await waits(chat, "name a planet"):
        return check(None, "it waited while the text was written")
    say("ME     (takes 'name a planet' back and sends 'name one fish' instead)")
    await app.edit("name a planet", "name one fish")
    await waits(chat, "name one fish")
    await chat.rest()
    await chat.show()
    check(await chat.mine() == [STORY, "name one fish"], "only the changed message was sent")
    check(len(await chat.replies()) == 2, "it was answered (READ IT: a fish, no planet)")
    await app.close()


async def app_remove(enzo: Enzo, kind: type) -> None:
    chat, app = await busy_app(enzo, kind, STORY)
    await app.later("name a planet")
    await app.later("name one bird")
    if not await waits(chat, "name a planet", "name one bird"):
        return check(None, "both waited while the text was written")
    say("ME     (removes 'name a planet')")
    await app.remove("name a planet")
    check(await waits(chat, "name one bird"), "only the other one waits")
    await chat.rest()
    await chat.show()
    check(await chat.mine() == [STORY, "name one bird"], "the removed one never ran")
    check(len(await chat.replies()) == 2, "two replies (READ IT: whole text, then a bird)")
    await app.close()


async def app_move(enzo: Enzo, kind: type) -> None:
    chat, app = await busy_app(enzo, kind, STORY)
    await app.later("name one red fruit")
    await app.later("name one bird")
    if not await waits(chat, "name one red fruit", "name one bird"):
        return check(None, "both waited while the text was written")
    say("ME     (moves the bird up)")
    await app.up("name one bird")
    check(await waits(chat, "name one bird", "name one red fruit"), "the bird is first")
    await chat.rest()
    await chat.show()
    mine = (await chat.mine())[1:]
    check(mine == ["name one bird", "name one red fruit"], "they went in that order")
    check(len(await chat.replies()) == 3, "each has its reply (READ IT: a bird, a red fruit)")
    await app.close()


async def app_stop(enzo: Enzo, kind: type) -> None:
    chat, app = await busy_app(
        enzo,
        kind,
        "make 8 text files in my enzo folder, one step at a time, never two in one step: 1.txt to "
        "8.txt, each with its number in it",
    )
    if not await chat.files(2):
        return check(None, "the job was caught in the middle")
    say("ME     (presses Stop)")
    await app.stop()
    await asyncio.sleep(3)
    had = len(enzo.files())
    await asyncio.sleep(15)
    await chat.show()
    check(len(enzo.files()) == had < 8, f"no file came after Stop: {had}, {len(enzo.files())}")
    check(not (await chat.look())["running"], "nothing runs any more")
    await app.close()


async def case_web_send_now(enzo: Enzo) -> None:
    chat, app = await busy_app(enzo, Web, STORY)
    await app.later("name one red fruit")
    if not await waits(chat, "name one red fruit"):
        return check(None, "it waited while the text was written")
    await app.page.locator(".bubble-row.left").first.wait_for()
    say("ME     (presses Send now)")
    await app.page.get_by_role("button", name="Send now").click()
    await app.shows("Stopped.")
    await chat.rest()
    await chat.show()
    check((await chat.mine())[-1] == "name one red fruit", "it went at once")
    replies = await chat.replies()
    check(len(replies[-1]) < 200, "and was answered (READ IT: a red fruit)")
    await app.close()


async def case_web_unsent(enzo: Enzo) -> None:
    """Words in the box, and a message Enzo never got, survive a closed tab (PR 453)."""
    await enzo.http.post("/setup/done")
    chat = await enzo.chat()
    app = Web(chat)
    await app.open()
    half, sent = "half a thought about", "what is 7 times 8? just the number"

    async def again(why: str) -> None:
        say(f"ME     ({why}, and opens the page again)")
        await app.page.close()
        app.page = await context.new_page()
        await app.page.goto(str(enzo.http.base_url))
        await app.box.wait_for()
        await asyncio.sleep(2)

    context = app.page.context
    await app.box.fill(half)
    await asyncio.sleep(1)
    await again("closes the tab with words in the box")
    check(await app.box.input_value() == half, "the half-typed words are back")
    await context.route("**/turns", lambda route: route.abort())
    await app.ask(sent)
    say(f"ME     {sent}   (Enzo can't be reached, so he never gets it)")
    await asyncio.sleep(1)
    check(not await chat.mine(), "Enzo has nothing")
    await again("closes the tab")
    check(await app.box.input_value() == sent, f"the message is back in the box: {await app.box.input_value()!r}")
    await context.unroute("**/turns")
    await app.page.get_by_role("button", name="Send", exact=True).click()
    await asyncio.sleep(2)
    await chat.rest()
    await chat.show()
    check(holds((await chat.replies() or [""])[-1], r"56"), "this time it is answered")
    await again("closes the tab once more")
    check(await app.box.input_value() == "", "nothing is left in the box")
    check(len(await chat.mine()) == 1, "Enzo has the message once")
    await app.close()


async def case_web_two_windows(enzo: Enzo) -> None:
    chat, app = await busy_app(enzo, Web, STORY)
    other = await app.window()
    await other.get_by_role("button", name="Stop", exact=True).wait_for()
    say("ME     name one bird (typed in the second window, for later)")
    await other.get_by_role("textbox", name="Message", exact=True).fill("name one bird")
    await other.get_by_role("button", name="Send later").click()
    await app.row("name one bird").wait_for()
    await chat.rest()
    await chat.show()
    await asyncio.sleep(1)
    said = []
    for page in (app.page, other):
        rows = await page.locator(".items .bubble-row .bubble").all_inner_texts()
        said.append([" ".join(t.split())[:60] for t in rows])
    check(said[0] == said[1] and len(said[0]) >= 4, f"both windows show the same chat: {said[1]}")
    check(len(await chat.replies()) == 2, "both were answered (READ IT: whole text, then a bird)")
    await app.close()


BUTTONS = {
    "add": app_add,
    "later": app_later,
    "edit": app_edit,
    "remove": app_remove,
    "move": app_move,
    "stop": app_stop,
}


CASES = {
    **{
        f"{app}-{name}": functools.partial(case, kind=kind)
        for app, kind in (("web", Web), ("term", Terminal))
        for name, case in BUTTONS.items()
    },
    "web-send-now": case_web_send_now,
    "web-two-windows": case_web_two_windows,
    "three-fast": case_three_fast,
    "change-halfway": case_change_halfway,
    "send-later": case_send_later,
    "take-back": case_take_back,
    "killed-waiting": case_killed_waiting,
    "closed-waiting": case_closed_waiting,
    "killed-after-change": case_killed_after_change,
    "sent-twice": case_sent_twice,
    "two-windows": case_two_windows,
    "stop": case_stop,
    "stop-helpers": case_stop_helpers,
    "web-unsent": case_web_unsent,
    "delete-forever": case_delete_forever,
    "renamed-tool": case_renamed_tool,
    "yes-and-gone": case_yes_and_gone,
}


async def main() -> int:
    from enzo import bundled_db
    from enzo.evals.harness import throwaway_database
    from enzo.paths import data_dir

    parser = argparse.ArgumentParser()
    parser.add_argument("case", choices=CASES)
    parser.add_argument("--model", default="gpt-luna")
    args = parser.parse_args()
    theirs = safe.their_backups()
    own = Path(tempfile.mkdtemp(prefix="enzo-queue-")).resolve()
    folder = own / "Enzo"
    folder.mkdir()
    head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True)
    ai = "SCRIPTED AI, PROVES NOTHING ABOUT ENZO" if SCRIPTED else f"REAL AI ({args.model})"
    say(f"case {args.case}, {ai}, commit {head.stdout.strip()}, {datetime.now(UTC):%Y-%m-%d %H:%M} UTC")
    base = os.environ.get("MONDAY_DATABASE") or bundled_db.url_for_command(data_dir(), create=True)
    assert base is not None
    (own / "data").mkdir()
    if (models := data_dir() / "models").is_dir():  # the search model, 90 MB: not fetched again
        (own / "data" / "models").symlink_to(models)
    async with throwaway_database(base) as db:
        enzo = Enzo(own, folder, db, args.model)
        try:
            await enzo.open()
            async with asyncio.timeout(900):
                await CASES[args.case](enzo)
        except JobEndedError:
            check(None, "the message was sent while Enzo worked: the AI ended its turn too early")
        finally:
            await enzo.close()
    shutil.rmtree(own, ignore_errors=True)
    check(safe.their_backups() == theirs, "nothing came into the person's own ~/Enzo-backups")
    print()
    for ok, words in CHECKS:
        print({True: "HOLDS    ", False: "FAILS    ", None: "NOT SHOWN"}[ok], words)
    good = bool(CHECKS) and all(ok is True for ok, _ in CHECKS)
    verdict = "PASSED, once the replies marked READ IT are right too" if good else "NOT PASSED"
    print(f"{verdict} ({ai})")
    return 0 if good else 1


if __name__ == "__main__":
    if sys.argv[1:] == ["serve"]:
        asyncio.run(serve(json.loads(os.environ["QUEUE_JOB"])))
    else:
        sys.exit(asyncio.run(main()))
