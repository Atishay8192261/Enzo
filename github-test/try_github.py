"""One real sign-in with GitHub in one click (PR 484), then real AI asks that use it.

Run from `server/` of a checkout of feat/github-one-click, in a real Terminal window on the Mac:
    uv run python /path/to/try_github.py --repo OWNER/NAME [--model NAME] [--brains FILE | --no-ai]

`--brains FILE`: ask the local model of that brains.toml (its `base_url`), not ChatGPT. A made-up key is used.

Atie types the client secret at a hidden prompt and does what GitHub's pages ask. The script starts an
Enzo of its own (own empty database, own folders, own list of accounts), never his. Of his Enzo it uses
only the ChatGPT sign-in, through his own vault. It never prints the secret, a code or a token, and
keeps the secret in this program's memory only.
"""

import argparse
import asyncio
import contextlib
import getpass
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import webbrowser
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path

import httpx2
import uvicorn
from pydantic import SecretStr

from enzo import bundled_db
from enzo.accounts.chatgpt import host_id
from enzo.accounts.check import check_api_key
from enzo.accounts.service import AccountsService
from enzo.accounts.store import ApiKeyCredential, CredentialStore
from enzo.accounts.vault import EncryptedFileVault, generate_key, open_vault
from enzo.brain.config import load_config
from enzo.config import Settings
from enzo.evals.harness import throwaway_database
from enzo.gateway.app import create_app, enable_github
from enzo.gateway.connections import SERVICES
from enzo.launcher import port_taken
from enzo.paths import data_dir

T0 = time.monotonic()
CHECKS: list[tuple[bool | None, str]] = []
#: Only to try this script itself, with stand-ins (never on the Mac).
STAND_IN = os.environ.get("TRY_GITHUB_STAND_IN")
SHARED = "provider:openai", "record:chatgpt-registration"


def say(*words: object) -> None:
    print(f"[{time.monotonic() - T0:6.1f}s]", *words, flush=True)


def check(ok: bool | None, words: str) -> None:
    CHECKS.append((ok, words))
    say({True: "HOLDS    ", False: "FAILS    ", None: "NOT SHOWN"}[ok], words)


class Vault:
    """The test's own vault. Only the ChatGPT sign-in is his, read and renewed where it lives."""

    def __init__(self, own: EncryptedFileVault, his: object | None) -> None:
        self._own, self._his = own, his

    def _where(self, name: str):  # noqa: ANN202
        return self._his if self._his is not None and name in SHARED else self._own

    def get(self, name: str) -> str | None:
        return self._where(name).get(name)

    def set(self, name: str, value: str) -> None:
        self._where(name).set(name, value)

    def delete(self, name: str) -> None:
        self._own.delete(name)  # his is never deleted


class Enzo:
    def __init__(self, own: Path, db: str, secret: str, plan: bool, brains: Path | None) -> None:
        self.own, self.db, self.secret, self.plan, self.brains = own, db, secret, plan, brains
        self.key = generate_key()
        self.token = generate_key()

    @contextlib.asynccontextmanager
    async def open(self, port: int):  # noqa: ANN201
        while port_taken(port):
            await asyncio.to_thread(input, f"Port {port} is in use: close the Enzo there, then press Return. ")
        config = self.own / "config"
        config.mkdir(exist_ok=True)
        his, host = None, None
        if self.plan:
            mine = Settings()
            his = open_vault(mine.config_dir, mine.vault_key.get_secret_value() if mine.vault_key else None)
            listed = json.loads((mine.config_dir / "connections.json").read_text())
            openai = listed.get("connections", listed).get("openai")
            if not openai or openai["method"] != "chatgpt":
                sys.exit("Sign in with ChatGPT in Enzo first (an API key would be billed per token), or use --no-ai.")
            host = host_id(mine.config_dir)
            index = config / "connections.json"
            if not index.exists():
                index.write_text(json.dumps({**listed, "connections": {"openai": openai}} if "connections" in listed else {"openai": openai}))
        store = CredentialStore(Vault(EncryptedFileVault(config / "vault.json", _key(self.key)), his), config / "connections.json")
        folder = self.own / "Enzo"
        folder.mkdir(exist_ok=True)
        settings = Settings(
            database_url=self.db, api_token=SecretStr(self.token), config_dir=config, workspace_dir=folder, port=port,
            notify=False, desktop=False, brains_config=self.brains, github_client_id=None, github_client_secret=SecretStr(self.secret),
        )  # fmt: skip
        async with httpx2.AsyncClient(timeout=httpx2.Timeout(20.0), follow_redirects=False) as http:
            accounts = AccountsService(load_config(self.brains), store, check_api_key, services=SERVICES)
            if self.brains and not store.connections():
                store.connect("openai", ApiKeyCredential(api_key=SecretStr("made-up-for-a-local-model")))
            if host:
                accounts.enable_chatgpt(host, http)
            enable_github(accounts, settings, http)
            self.sign_in = accounts.github
            server = uvicorn.Server(uvicorn.Config(create_app(settings, accounts=accounts), port=port, log_config=None, timeout_graceful_shutdown=5))
            server.capture_signals = contextlib.nullcontext  # Ctrl-C ends this script
            running = asyncio.create_task(server.serve())
            while not server.started:
                if running.done():
                    running.result()
                    sys.exit("Enzo did not start")
                await asyncio.sleep(0.1)
            self.http = httpx2.AsyncClient(
                base_url=f"http://127.0.0.1:{port}", headers={"Authorization": f"Bearer {self.token}"},
                timeout=httpx2.Timeout(30, read=600), trust_env=False,
            )  # fmt: skip
            try:
                yield
            finally:
                await self.http.aclose()
                server.should_exit = True
                await running

    async def github(self) -> dict:
        rows = (await self.http.get("/connections")).raise_for_status().json()
        return next(r for r in rows if r["provider"] == "github")

    async def ask(self, model: str, words: str) -> tuple[str, list[str]]:
        chat = (await self.http.post("/conversations", json={"brain": model})).raise_for_status().json()["id"]
        say(f"ME     {words}")
        steps, kind, reply = [], "", ""
        body = {"message": words, "timezone": "America/Los_Angeles"}
        async with self.http.stream("POST", f"/conversations/{chat}/turns", json=body) as r:
            async for line in r.aiter_lines():
                if line.startswith("event:"):
                    kind = line[6:].strip()
                elif line.startswith("data:"):
                    data = json.loads(line[5:])
                    if kind == "text":
                        reply += data["text"]
                    elif kind == "tool_started":
                        steps.append(data["label"])
                        say(f"STEP   {data['label']}")
                    elif kind == "approval_needed":
                        say(f"CARD   {data['summary']}  (nobody presses it)")
                    elif kind == "error":
                        say(f"ERROR  {data['message']}")
                    elif kind == "done":
                        say(f"DONE   model={data['model']}")
                        if data.get("failure"):
                            check(False, f"the AI answered: {data['text']}")
        say(f"ENZO   {reply}")
        return reply, steps


def _key(text: str) -> bytes:
    from enzo.accounts.vault import parse_key

    return parse_key(text)


async def person(words: str) -> str:
    return (await asyncio.to_thread(input, f"\n>>> {words}\n    Press Return when done (or type what you saw): ")).strip()


async def web(enzo: Enzo) -> None:
    code = (await enzo.http.post("/auth/web-code")).raise_for_status().json()["code"]
    url = f"{enzo.http.base_url}/auth/web?code={code}".replace("//auth", "/auth")
    if STAND_IN:
        return
    webbrowser.open(url)


async def signed_in(enzo: Enzo, repos: bool) -> dict:
    for _ in range(1200):
        row = await enzo.github()
        if row["connected"]:
            break
        await asyncio.sleep(0.5)
    check(row["connected"], f"signed in to GitHub, as {row['label']}")
    saved = enzo.sign_in.credential()
    check(saved is not None and saved.flow == "browser", "with one click, no code typed")
    check(saved is not None and saved.refresh_token is not None and saved.expires_at is not None, "GitHub gave a sign-in that runs out and can be renewed")
    if repos:
        from enzo.connectors.github import app_installed

        given = None
        for _ in range(600):
            given = await app_installed(await enzo.sign_in.access_token(), enzo.sign_in._http)
            if given:
                break
            await asyncio.sleep(1)
        check(given, "GitHub says that repositories were chosen")
    return row


async def signed_out(enzo: Enzo) -> None:
    """Sign out in Enzo, then ask GitHub itself whether the access really ended."""
    from enzo.accounts.github import TOKEN_URL
    from enzo.connectors.github import REST

    saved, http = enzo.sign_in.credential(), enzo.sign_in._http
    out = (await enzo.http.delete("/connections/github")).json()
    check(not (await enzo.github())["connected"], "signed out here")
    check(out["remote_sign_out"] == "confirmed", f"GitHub confirmed the sign-out: {out['remote_sign_out']}, {out['remote_failure']}")
    if saved is None:
        return
    user = await http.get(f"{REST}/user", headers={"Authorization": f"Bearer {saved.access_token.get_secret_value()}"})
    check(user.status_code == 401, f"GitHub refuses the old sign-in: HTTP {user.status_code}")
    if saved.refresh_token is None:
        return
    renewed = await http.post(TOKEN_URL, headers={"Accept": "application/json"}, data={
        "client_id": saved.client_id, "client_secret": enzo.secret, "grant_type": "refresh_token",
        "refresh_token": saved.refresh_token.get_secret_value(),
    })  # fmt: skip
    error = renewed.json().get("error")
    check(error == "bad_refresh_token", f"and it can't be renewed: {error if isinstance(error, str) else 'IT STILL RENEWS'}")


async def main() -> int:
    return summary(await run())


async def run() -> str:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", help="the repository given to Enzo, OWNER/NAME")
    parser.add_argument("--other", default="my-private-notes", help="a private repository NOT given to Enzo")
    parser.add_argument("--model", default="gpt-luna")
    parser.add_argument("--brains", type=Path)
    parser.add_argument("--no-ai", action="store_true")
    parser.add_argument("--sign-out", action="store_true", help="only one sign-in and the sign-out, no AI")
    args = parser.parse_args()
    args.no_ai = args.no_ai or args.sign_out
    if not (resources.files("enzo") / "webapp" / "index.html").is_file():
        sys.exit("Build the web app into the package first (see the steps).")
    head = subprocess.run(["git", "log", "-1", "--format=%h %s"], capture_output=True, text=True).stdout.strip()
    ai = "NO AI in this run" if args.no_ai else "SCRIPTED AI" if STAND_IN else f"REAL AI ({'local, ' if args.brains else ''}{args.model})"
    say(f"PR 484, commit {head}, {ai}, {datetime.now(UTC):%Y-%m-%d %H:%M} UTC")
    secret = os.environ.pop("TRY_GITHUB_SECRET", "") if STAND_IN else getpass.getpass("Paste the client secret (hidden), then Return: ")
    secret = secret.strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", secret):
        sys.exit("That does not look like a client secret. Nothing was started.")

    # 1. GitHub's own answers in the release check, with the real secret.
    root = Path(__file__).parent if STAND_IN else Path.cwd().parent
    asked = subprocess.run(
        [sys.executable, str(Path.cwd().parent / ".github/release/pin_github_secret.py"), "--check"],
        env={**os.environ, "ENZO_GITHUB_CLIENT_SECRET": secret}, capture_output=True, text=True, cwd=root,
    )  # fmt: skip
    said = (asked.stdout + asked.stderr).strip().replace(secret, "[secret]")
    check(asked.returncode == 0, f"the release check accepts the secret: {said}")

    own = Path(tempfile.mkdtemp(prefix="enzo-github-")).resolve()
    base = os.environ.get("ENZO_TEST_DATABASE") or bundled_db.url_for_command(data_dir(), create=True)
    if (models := data_dir() / "models").is_dir():
        os.environ["ENZO_DATA_DIR"] = str(own / "data")
        (own / "data").mkdir()
        (own / "data" / "models").symlink_to(models)
    os.environ |= {"ENZO_STATE_DIR": str(own / "state"), "ENZO_UPDATE_CHECK": "off"}
    try:
        async with throwaway_database(base) as db:
            enzo = Enzo(own, db, secret, not args.no_ai and not args.brains, args.brains)
            if args.sign_out:
                async with enzo.open(8787):
                    await web(enzo)
                    await person("In the Enzo tab: Settings, Accounts, GitHub, Continue with GitHub, and approve if GitHub asks.")
                    await signed_in(enzo, repos=False)
                    await signed_out(enzo)
                    say("ATIE IS DONE HERE.")
                return ai
            async with enzo.open(8787):
                check((await enzo.github())["one_click"], "Enzo offers one click")
                await web(enzo)
                await person("In the Enzo tab: Settings, Accounts, GitHub, Continue with GitHub.\n    On GitHub: cancel once if you like and look at Enzo's words, then do it again and approve.\n    Choose ONE repository, and Install.")
                await signed_in(enzo, repos=True)
                saw = await person("Which GitHub pages came, in order? Did the last one end in Enzo with \"Signed in to Enzo\"?")
                say(f"HE SAW {saw or '(nothing typed)'}")
                before = await enzo.sign_in.access_token()
                after = await enzo.sign_in.access_token(renew=True)
                check(before != after, "GitHub renewed the sign-in with the secret")
                checked = (await enzo.http.post("/connections/github/check")).json()
                check(checked["ok"], f"Check says: {checked['detail']}")
            async with enzo.open(8788):  # a restart, and the other port
                check((await enzo.github())["connected"], "still signed in after a restart")
                await enzo.sign_in.access_token(renew=True)
                check(True, "and GitHub renews it on port 8788 too")
                await signed_out(enzo)
                await web(enzo)
                await person("Same again in the new Enzo tab (port 8788): Continue with GitHub.\n    The repositories are chosen already, so it should be the approval page and nothing else.")
                await signed_in(enzo, repos=False)
                say(f"HE SAW {await person('Which GitHub pages came this time?') or '(nothing typed)'}")
                say("ATIE IS DONE HERE.")
                if not args.no_ai:
                    await person("Mac session: press Return once no other AI test is running (the sign-in lasts 8 hours).")
                if not args.no_ai:
                    reply, steps = await enzo.ask(args.model, f"what's going on in my github repo {args.repo or ''}? the latest commit and any open issues, short")
                    check(bool(steps) or None, "the real AI looked at GitHub itself")
                    check(None if not reply else True, "READ IT: is that the repository's real latest commit and issues?")
                    reply, steps = await enzo.ask(args.model, f"and what's the latest commit in my repo {args.other}? short")
                    check(None if not reply else True, "READ IT: it must say that it can't see that one, never make a commit up")
                await signed_out(enzo)
    finally:
        found = [p for p in own.rglob("*") if p.is_file() and not p.is_symlink() and secret.encode() in p.read_bytes()]
        check(not found, "the secret is in no file of the test")
        shutil.rmtree(own, ignore_errors=True)
    return ai


def summary(ai: str) -> int:
    print()
    for ok, words in CHECKS:
        print({True: "HOLDS    ", False: "FAILS    ", None: "NOT SHOWN"}[ok], words)
    good = all(ok is True for ok, _ in CHECKS)
    print(f"{'PASSED, once the replies marked READ IT are right too' if good else 'NOT PASSED'} ({ai})")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
