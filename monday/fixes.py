"""Real AI asks for the stuck 0.4.2 fixes (PRs 458, 435, 414, 415). Nothing here is scripted.

Run from `server/` of the test build:
    uv run python ../monday/fixes.py CASE [--model gpt-luna]
Each case starts a whole Enzo of its own: own process, own bundled database, own folders, own
port. It shares only the ChatGPT sign-in of the Enzo on this computer.
"""

import argparse
import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx2

sys.path.insert(0, os.getcwd())

import safe  # noqa: E402 - beside this file
T0 = time.monotonic()
ENV = dict(os.environ)  # what the Enzo under test starts with: it finds the real sign-in there
#: Cards the person says yes to here. Any other card ends the case.
YES = {"remember", "note_person", "forget_person", "create_file", "delegate"}
#: Only to try this script itself, with no real AI: a scripted model answers.
SCRIPTED = os.environ.get("MONDAY_SCRIPTED_AI")
AI = "SCRIPTED AI, PROVES NOTHING ABOUT ENZO" if SCRIPTED else ""


def say(*words: object) -> None:
    print(f"[{time.monotonic() - T0:6.1f}s]", *words, flush=True)


# ---- the Enzo under test: `enzo serve` as the apps start it, in a process of its own ----


def serve(own: Path, port: int) -> int:
    from enzo.accounts.chatgpt import host_id
    from enzo.accounts.check import check_api_key
    from enzo.accounts.service import AccountsService
    from enzo.accounts.vault import open_vault
    from enzo.brain.config import load_config
    from enzo.config import Settings
    from enzo.gateway.connections import SERVICES
    from tests.real.run import SharedStore, SharedVault

    if SCRIPTED:
        own_folders(own, port)
        from enzo import backup, cli

        backup.default_folder = lambda: own / "Enzo-backups"  # never the real ~/Enzo-backups
        return cli.serve_gateway(managed=True)

    mine = Settings()
    key = mine.vault_key.get_secret_value() if mine.vault_key else None
    store = SharedStore(
        SharedVault(open_vault(mine.config_dir, key)), mine.config_dir / "connections.json"
    )
    openai = store.connections().get("openai")
    if openai is None or openai.method != "chatgpt":
        sys.exit("Sign in with ChatGPT in Enzo first (an API key would be billed per token).")
    accounts = AccountsService(load_config(None), store, check_api_key, services=SERVICES)
    accounts.enable_chatgpt(host_id(mine.config_dir), httpx2.AsyncClient(timeout=20.0))
    own_folders(own, port)

    import enzo.gateway.app as app
    from enzo import backup, cli

    made = app.create_app
    app.create_app = lambda settings, **more: made(settings, accounts=accounts, **more)
    backup.default_folder = lambda: own / "Enzo-backups"  # never the real ~/Enzo-backups
    return cli.serve_gateway(managed=True)


def own_folders(own: Path, port: int) -> None:
    keep = {"ENZO_BRAINS_CONFIG", "ENZO_USE_ENV_KEYS", "ENZO_VAULT_KEY"} if SCRIPTED else set()
    for name in [n for n in os.environ if n.startswith("ENZO_") and n not in keep]:
        del os.environ[name]
    os.environ |= {
        **safe.OFF,
        "ENZO_DATA_DIR": str(own / "data"),
        "ENZO_STATE_DIR": str(own / "state"),
        "ENZO_CONFIG_DIR": str(own / "config"),
        "ENZO_WORKSPACE_DIR": str(own / "Enzo"),
        "ENZO_PORT": str(port),
        "ENZO_NOTIFY": "false",
        "ENZO_DESKTOP": "false",
        "ENZO_BROWSER_HEADLESS": "true",
    }


# ---- the person: opens the app, types, says yes, closes the window ----


class Enzo:
    def __init__(self, own: Path, model: str) -> None:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.own, self.model, self.state = own, model, own / "state"
        self.said = own / "gateway.txt"
        self.process: subprocess.Popen[bytes] | None = None
        self.http = httpx2.AsyncClient()

    async def open(self) -> str:
        """Start it and open an app on it. What the start printed."""
        from enzo import launcher

        for name in ("data", "state", "config", "Enzo"):
            (self.own / name).mkdir(parents=True, exist_ok=True)
        own_folders(self.own, self.port)
        env = dict(ENV, STUCK=json.dumps([str(self.own), self.port]))
        with self.said.open("wb") as out:
            self.process = subprocess.Popen(
                [sys.executable, __file__, "serve"], env=env, stdout=out, stderr=out
            )
        for _ in range(1800):
            if self.process.poll() is not None:
                sys.exit("Enzo ended while it started:\n" + self.said.read_text()[-2000:])
            if launcher.health(self.port) is not None:
                break
            await asyncio.sleep(0.1)
        else:
            sys.exit("Enzo did not start in 3 minutes")
        launcher.attach(self.state, self.port, say=say)
        self.http = httpx2.AsyncClient(
            base_url=f"http://127.0.0.1:{self.port}",
            headers=launcher.auth_headers(self.state, self.port),
            timeout=httpx2.Timeout(30, read=600),
            trust_env=False,
        )
        return self.said.read_text()

    async def close_window(self) -> list[str]:
        """The last app closes, with the launcher's own code. What it said."""
        from enzo import launcher

        said: list[str] = []
        await self.http.aclose()
        await asyncio.to_thread(launcher.release, self.state, self.port, say=said.append)
        say("(closes the last window)", *said)
        return said

    def runs(self) -> bool:
        return self.process is not None and self.process.poll() is None

    async def ended(self, seconds: float) -> float | None:
        """After how many seconds it stopped by itself; None: it still runs."""
        began = time.monotonic()
        while time.monotonic() - began < seconds:
            if not self.runs():
                return round(time.monotonic() - began, 1)
            await asyncio.sleep(0.1)
        return None

    async def stop(self) -> None:
        await self.http.aclose()
        if self.runs():
            assert self.process is not None
            self.process.terminate()
            try:
                await asyncio.to_thread(self.process.wait, 40)
            except subprocess.TimeoutExpired:
                self.process.kill()

    async def get(self, path: str) -> dict:
        return (await self.http.get(path)).raise_for_status().json()

    async def chat(self, name: str) -> "Chat":
        made = await self.http.post("/conversations", json={"brain": self.model})
        return Chat(self, name, str(made.raise_for_status().json()["id"]))


class Chat:
    def __init__(self, enzo: Enzo, name: str, id: str) -> None:
        self.enzo, self.name, self.id = enzo, name, id
        self.cards: list[dict] = []
        self.reply, self.began, self.failed = "", asyncio.Event(), False

    async def _go(self, path: str, body: dict) -> None:
        url = f"/conversations/{self.id}/{path}"
        async with self.enzo.http.stream("POST", url, json=body) as r:
            if r.status_code != 200:
                raise RuntimeError(f"HTTP {r.status_code}: {(await r.aread())[:300]!r}")
            kind = ""
            async for line in r.aiter_lines():
                if line.startswith("event:"):
                    kind = line[6:].strip()
                elif line.startswith("data:"):
                    self._heard(kind, json.loads(line[5:]))

    def _heard(self, kind: str, data: dict) -> None:
        if kind == "approval_needed":
            self.cards.append(data)
            say(f"{self.name} CARD   {data['summary']}")
        elif kind == "tool_finished":
            say(f"{self.name} STEP   {data['label']}")
        elif kind == "error":
            self.failed = True
            say(f"{self.name} ERROR  {data['message']}")
        elif kind == "done":
            self.reply = data["text"] or self.reply
            say(f"{self.name} DONE   stop={data['stop']} model={data['model']} {data['usage']}")
            say(f"{self.name} ENZO   {data['text']}")
        if kind not in {"approval_needed", "done", "error"}:
            self.began.set()

    async def ask(self, words: str) -> str:
        say(f"{self.name} ME     {words}")
        self.reply = ""
        body = {"message": words, "timezone": "America/Los_Angeles", "device": "web"}
        await self._go("turns", body)
        while self.cards:
            cards, self.cards = self.cards, []
            for card in cards:
                if card["tool"] not in YES:
                    sys.exit(f"A card this test says no to: {card['tool']}: {card['summary']}")
                url = f"/conversations/{self.id}/approvals/{card['id']}"
                (await self.enzo.http.post(url, json={"approved": True})).raise_for_status()
            await self._go("resume", {})
        return self.reply


CHECKS: list[tuple[bool | None, str]] = []
MARK = {True: "HOLDS    ", False: "FAILS    ", None: "NOT SHOWN"}


def check(ok: bool | None, words: str) -> None:
    """None: the AI did not bring it about, so this run shows nothing either way."""
    CHECKS.append((ok, words))
    say(MARK[ok], words)


def has(text: str, *words: str) -> bool:
    return all(w.lower() in text.lower() for w in words)


# ---- what is saved, read straight from the database ----


async def rows(enzo: Enzo, sql: str, **values: object) -> list[tuple]:
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    from enzo import bundled_db

    engine = create_async_engine(await asyncio.to_thread(bundled_db.start, enzo.own / "data"))
    try:
        async with engine.connect() as conn:
            return [tuple(r) for r in await conn.execute(text(sql), values)]
    finally:
        await engine.dispose()


async def where_saved(enzo: Enzo, word: str) -> dict[str, int]:
    """Where the model could still read ``word``, but for the person's typed words and Enzo's own
    replies, which stay on purpose: by place, how many."""
    from enzo.brain.models import Message, TextPart

    found: dict[str, int] = {}

    def hit(place: str, words: object) -> None:
        if word.lower() in str(words).lower():
            found[place] = found.get(place, 0) + 1

    for (body,) in await rows(enzo, "SELECT body FROM messages"):
        m = Message.model_validate(body if isinstance(body, dict) else json.loads(body))
        for part in m.parts[1:] if m.role == "user" else m.parts:
            if m.role == "assistant" and isinstance(part, TextPart):
                continue
            hit("notes added to a message" if m.role == "user" else f"{m.role} {part.type}", part)
    for r in await rows(enzo, "SELECT arguments_json, result, label FROM tool_calls"):
        hit("a step", r)
    for r in await rows(enzo, "SELECT arguments, summary, detail FROM approvals"):
        hit("a card", r)
    return found


# ---- the cases ----


async def case_backup(enzo: Enzo) -> None:
    """PR 458: the copy is made before the database changes, and it can be put back."""
    from alembic import command
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    import enzo as package
    from enzo import backup, bundled_db

    await enzo.open()
    chat = await enzo.chat("one")
    await chat.ask("my sister nora lands friday at 6:40pm, gate B12. just say ok")
    await enzo.stop()

    # The database as the Enzo before this one leaves it: its newest migration taken back.
    config = Config()
    config.set_main_option("script_location", str(Path(package.__file__).parent / "migrations"))
    head = ScriptDirectory.from_config(config).get_revision("head")
    assert head is not None
    url = await asyncio.to_thread(bundled_db.start, enzo.own / "data")
    os.environ["ENZO_DATABASE_URL"] = url
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    await asyncio.to_thread(command.downgrade, config, str(head.down_revision))
    del os.environ["ENZO_DATABASE_URL"]
    say(f"the database is at {head.down_revision} now, as an older Enzo leaves it")

    said = await enzo.open()
    lines = [x for x in said.splitlines() if "backed it up first to" in x]
    check(len(lines) == 1, f"the start says it once: {lines}")
    home = enzo.own / "Enzo-backups"
    copies = sorted((home / "before-updates").glob("*.tar.gz"))
    check(len(copies) == 1, f"one copy: {[c.name for c in copies]}")
    modes = [oct(p.stat().st_mode & 0o777) for p in (home, home / "before-updates", *copies)]
    check(modes == ["0o700", "0o700", "0o600"], f"only the person can open them: {modes}")
    now = await rows(enzo, "SELECT version_num FROM alembic_version")
    check(now == [(head.revision,)], f"the database is up to date: {now}")
    old = Chat(enzo, "one", chat.id)
    reply = await old.ask("when does my sister land and at which gate?")
    check(has(reply, "6:40", "B12"), "after the update the old chat still knows both")
    await enzo.stop()
    if not copies:
        return

    await enzo.open()
    again = len(list((home / "before-updates").glob("*.tar.gz")))
    check(again == 1, f"the next start changes nothing, so it makes no second copy: {again}")
    await enzo.stop()

    other = Enzo(enzo.own / "other-computer", enzo.model)
    await other.open()
    await other.stop()
    own_folders(other.own, other.port)
    place = backup.Folders(
        workspace=other.own / "Enzo", data=other.own / "data", config=other.own / "config"
    )
    backup.default_folder = lambda: other.own / "Enzo-backups"
    url = await asyncio.to_thread(bundled_db.start, other.own / "data")
    back = await asyncio.to_thread(
        lambda: backup.restore(copies[0], url, place, replace=True, trust=True, ports=[other.port])
    )
    say(f"put the copy into a new Enzo: {back.counts}")
    try:
        await other.open()
        old = Chat(other, "put back", chat.id)
        reply = await old.ask("remind me, when does nora land and which gate?")
        check(has(reply, "6:40", "B12"), "the copy, put into a new Enzo, knows both")
    finally:
        await other.stop()


STORY = "write a story of about 600 words about a lighthouse keeper called Odile, right here in the chat"


async def case_close(enzo: Enzo) -> None:
    """PR 435: closing the last window in the middle of a reply loses nothing."""
    await enzo.open()
    chat = await enzo.chat("story")
    typing = asyncio.create_task(chat.ask(STORY))
    await asyncio.wait_for(chat.began.wait(), 120)
    await asyncio.sleep(2)
    if typing.done():
        check(None, "the window closed while Enzo was still writing")
        return
    typing.cancel()
    await asyncio.gather(typing, return_exceptions=True)
    said = await enzo.close_window()
    check(any("to finish 1 running job" in s for s in said), f"it says that it stays on: {said}")
    check(enzo.runs(), "Enzo still runs right after the window closed")
    after = await enzo.ended(300)
    check(after is not None, f"it stopped by itself, {after} s later")
    if after is None:
        return
    await enzo.open()
    saved = await rows(
        enzo, "SELECT role, body::text FROM messages WHERE conversation_id = :c ORDER BY seq",
        c=chat.id,
    )  # fmt: skip
    check([r for r, _ in saved] == ["user", "assistant"], f"saved: {[r for r, _ in saved]}")
    if not saved:
        return
    count = len(saved[-1][1].split())
    check(count > 300, f"the whole reply is there: about {count} words")
    chat = Chat(enzo, "story", chat.id)
    await chat.ask("what is the very last sentence of the story you wrote me? just that sentence")
    last = chat.reply.strip().strip('"“”').rstrip(".!?…")[-40:]
    held = json.dumps(last, ensure_ascii=False)[1:-1]
    check(bool(last) and held in saved[-1][1], "READ IT: the last sentence it names is the saved one")
    said = await enzo.close_window()  # nothing runs now
    after = await enzo.ended(20)
    check(said == [] and after is not None, f"with nothing to do it stops at once: {after} s")


async def case_close_helper(enzo: Enzo) -> None:
    """PR 435: closing the last window while a helper works."""
    await enzo.open()
    chat = await enzo.chat("boss")
    await chat.ask(
        "give this to a helper in the background, don't do it yourself: write a story of about "
        "400 words about a fox called Bramble and save it as bramble.txt in my enzo folder"
    )
    helpers = (await enzo.get("/helpers"))["helpers"]
    if not helpers or helpers[0]["status"] != "working":
        check(None, f"a helper was at work: {[h['status'] for h in helpers]}")
        return
    said = await enzo.close_window()
    check(any("to finish" in s for s in said), f"it says that it stays on: {said}")
    after = await enzo.ended(420)
    check(after is not None, f"it stopped by itself, {after} s later")
    await enzo.open() if after is not None else None
    helpers = (await enzo.get("/helpers"))["helpers"] if after is not None else helpers
    status = helpers[0]["status"]
    check(None if status == "waiting" else status == "done", f"the helper is {status}")
    file = enzo.own / "Enzo" / "bramble.txt"
    count = len(file.read_text().split()) if file.exists() else 0
    check(count > 200, f"its file is there: {count} words")
    if after is not None:
        await Chat(enzo, "boss", chat.id).ask("did the helper finish? where is the story?")
        say("READ IT: the reply says that it is finished and names bramble.txt")


async def gone(enzo: Enzo, word: str, chat: Chat, question: str, *typed: Chat) -> None:
    """``typed``: chats where the person typed the word. Their own words stay when a memory goes,
    and Enzo can find them again, so those chats go too before the question."""
    left = await where_saved(enzo, word)
    check(left == {}, f"{word!r} is nowhere the model reads from a saved chat: {left or 'nowhere'}")
    for t in typed:
        (await enzo.http.delete(f"/conversations/{t.id}")).raise_for_status()
        (await enzo.http.delete(f"/conversations/trash/{t.id}")).raise_for_status()
    before = chat.reply
    reply = await chat.ask(question)
    if has(before, word):
        check(None, "Enzo's own reply had said the word, and replies stay: ask again")
        return
    check(not chat.failed, "the chat goes on: the AI took the edited history")
    check(bool(reply) and not has(reply, word), "asked again in the same chat, Enzo does not know it")
    fresh = await enzo.chat("fresh")
    reply = await fresh.ask(question)
    check(bool(reply) and not has(reply, word), "nor in a new chat")


async def case_forget_memory(enzo: Enzo) -> None:
    """PR 414: a deleted memory leaves the chats it was recalled into."""
    word = "Thunderpickle"
    await enzo.open()
    tell = await enzo.chat("tell")
    await tell.ask(f"remember this: my bike is called {word}")
    kept = [m for m in (await enzo.get("/memory"))["memories"] if has(m["text"], word)]
    if not kept:
        check(None, "Enzo kept the memory")
        return
    chat = await enzo.chat("recalled")
    await chat.ask(
        "should i oil my bike chain before or after i wash my bike? one short sentence, and don't "
        "say my bike's name"
    )
    was = await where_saved(enzo, word)
    say(f"before the delete it is in: {was}")
    if "notes added to a message" not in was:
        check(None, "the memory was recalled into the second chat")
        return
    for m in kept:
        (await enzo.http.delete(f"/memory/{m['id']}")).raise_for_status()
    say("(deletes the memory in Settings)")
    await gone(enzo, word, chat, "what is my bike called?", tell)


async def case_forget_person(enzo: Enzo) -> None:
    """PR 415: a forgotten person's facts leave the chats they were recalled into."""
    word = "typewriter"
    await enzo.open()
    tell = await enzo.chat("tell")
    await tell.ask(f"make a note about my coworker Tamsin: she collects antique {word}s")
    if not any(has(json.dumps(p), "tamsin", word) for p in (await enzo.get("/people"))["people"]):
        check(None, "Enzo kept the note about Tamsin")
        return
    chat = await enzo.chat("recalled")
    await chat.ask(
        "what color wrapping paper should i use for Tamsin's present? one short sentence, and "
        "don't mention her hobbies"
    )
    was = await where_saved(enzo, word)
    say(f"before the delete it is in: {was}")
    if "notes added to a message" not in was:
        check(None, "Tamsin's facts were recalled into the second chat")
        return
    forget = await enzo.chat("forget")
    await forget.ask("forget everything you know about my coworker Tamsin")
    if any(has(p["name"], "tamsin") for p in (await enzo.get("/people"))["people"]):
        check(None, "Enzo forgot Tamsin")
        return
    await gone(enzo, word, chat, "what does Tamsin collect?", tell, forget)


CASES = {
    "backup": case_backup,
    "close": case_close,
    "close-helper": case_close_helper,
    "forget-memory": case_forget_memory,
    "forget-person": case_forget_person,
}


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("case", choices=CASES)
    parser.add_argument("--model", default="gpt-luna")
    args = parser.parse_args()
    theirs = safe.their_backups()
    from enzo.paths import data_dir

    real = data_dir()  # this computer's own Enzo: only its search model is used
    own = Path(tempfile.mkdtemp(prefix="enzo-stuck-")).resolve()
    (own / "data").mkdir()
    if (real / "models").is_dir():  # 90 MB: not fetched again
        (own / "data" / "models").symlink_to(real / "models")
    head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True)
    say(f"case {args.case}, {AI or f'REAL AI ({args.model})'}, commit {head.stdout.strip()}, "
        f"{datetime.now(UTC):%Y-%m-%d %H:%M} UTC")  # fmt: skip
    enzo = Enzo(own, args.model)
    try:
        async with asyncio.timeout(1500):
            await CASES[args.case](enzo)
    finally:
        await enzo.stop()
    check(safe.their_backups() == theirs, "nothing came into the person's own ~/Enzo-backups")
    print()
    for ok, words in CHECKS:
        print(MARK[ok], words)
    good = bool(CHECKS) and all(ok is True for ok, _ in CHECKS)
    print("PASSED, once the lines marked READ IT are right too" if good else "NOT PASSED", AI)
    if good:
        shutil.rmtree(own, ignore_errors=True)
    else:
        print(f"kept to look at: {own}")
    return 0 if good else 1


if sys.argv[1:] == ["serve"]:
    folder, number = json.loads(os.environ["STUCK"])
    sys.exit(serve(Path(folder), number))
else:
    sys.exit(asyncio.run(main()))
