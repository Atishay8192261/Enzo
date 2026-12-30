"""Gemini as a person connects and uses it, on real Gemini: a fresh Enzo of its own, as it ships.

    uv run python -m tests.real.gemini_account             about 35 cents of the Google credit
    uv run python -m tests.real.gemini_account --free      $0, on a key with no billing: no Neon
    uv run python -m tests.real.gemini_account --scripted  tries this script with no AI: no proof

The key is read from the Mac's Keychain (gemini.py) into this process, which gives it to that Enzo
over HTTP on this computer, as the web app does. That Enzo has its own folders and database, all
in one temporary folder, and touches nothing of the person's own Enzo.
"""

import argparse
import base64
import contextlib
import json
import os
import subprocess
import sys
import tempfile
import time
from importlib import resources
from pathlib import Path
from typing import Any

import httpx2

from enzo.brain.config import load_config
from tests.fakes import fake_key
from tests.real import fake_gemini
from tests.real.gemini import FREE_ITEM, ITEM, key_from_keychain
from tests.real.run import picture
from tests.schedule.test_delivery import free_port

MODELS = [n for n, b in load_config().brains.items() if b.provider_name == "gemini"][::-1]
#: The strongest has no free tier (aistudio.google.com/docs/pricing, read 2026-12-30).
FREE = [n for n in MODELS if n != "gemini-neon"]
#: Between two asks on a free key. Google prints no free limits: 5 calls a minute is what others
#: measured on its older Flash models, and an ask takes one call, or two with a tool.
WAIT_S = 30.0
#: Said and stopped at: it should take a third of it.
MOST_USD = 1.0


class Checks:
    def __init__(self) -> None:
        self.failed = 0

    def __call__(self, what: str, held: bool, saw: object = "") -> None:
        self.failed += not held
        print(f"{'ok  ' if held else 'FAIL'} {what}  {str(saw)[:300]}", flush=True)


@contextlib.contextmanager
def _enzo(home: Path, brains: Path) -> Any:
    port = free_port()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ENZO_", "XDG_"))} | {
        "HOME": str(home),
        "ENZO_CONFIG_DIR": str(home / "config"),
        "ENZO_DATA_DIR": str(home / "data"),
        "ENZO_STATE_DIR": str(home / "state"),
        "ENZO_WORKSPACE_DIR": str(home / "Enzo"),
        "ENZO_PORT": str(port),
        "ENZO_BRAINS_CONFIG": str(brains),
        "ENZO_VAULT_KEY": base64.b64encode(os.urandom(32)).decode(),
        "ENZO_EMBEDDINGS": "off",
        "ENZO_UPDATE_CHECK": "off",
        "ENZO_NOTIFY": "0",
        "ENZO_DESKTOP": "0",
    }
    url = f"http://127.0.0.1:{port}"
    with (home / "gateway.log").open("wb") as log:
        gateway = subprocess.Popen(
            [sys.executable, "-m", "enzo.cli", "serve"], env=env, stdout=log, stderr=log
        )
    try:
        for _ in range(1800):
            if gateway.poll() is not None:
                sys.exit((home / "gateway.log").read_text()[-3000:])
            with contextlib.suppress(httpx2.HTTPError):
                if httpx2.get(f"{url}/healthz", trust_env=False).status_code == 200:
                    break
            time.sleep(0.1)
        token = (home / "state" / "gateway-token").read_text().strip()
        with httpx2.Client(
            base_url=url, headers={"Authorization": f"Bearer {token}"}, timeout=300, trust_env=False
        ) as http:
            yield http
    finally:
        gateway.terminate()
        gateway.wait(60)


def _say(http: httpx2.Client, chat: str, message: str, images: list[str]) -> dict[str, Any]:
    """What ``done`` says of the reply."""
    body = {"message": message, "timezone": "America/New_York", "images": images}
    sent = http.post(f"/conversations/{chat}/turns", json=body).raise_for_status().text
    data = [line[6:] for line in sent.splitlines() if line.startswith("data: ")]
    done: dict[str, Any] = json.loads(data[-1])
    return done


def _use(
    http: httpx2.Client,
    home: Path,
    check: Checks,
    models: list[str],
    *,
    scripted: bool,
    wait: float,
) -> None:
    listed = {b["name"]: b for b in http.get("/brains").json()}
    check("three models to pick, all see pictures",
          all(listed[n]["available"] and listed[n]["vision"] for n in MODELS), MODELS)  # fmt: skip
    note = http.post(
        "/images", content=picture("Gate code\nB 4172"), headers={"content-type": "image/png"}
    ).raise_for_status()
    # One chat, on to the next model each time: what one model signed goes to the next one.
    chat = http.post("/conversations", json={"brain": models[0]}).raise_for_status().json()["id"]
    for n, name in enumerate(models):  # never the same ask twice: Enzo offers a playbook then
        http.put(f"/conversations/{chat}/brain", json={"brain": name}).raise_for_status()
        write = f'tool create_file {{"path": "{name}.txt", "content": "made by {name}"}}'
        if not scripted:
            write = f'Make a file named {name}.txt with exactly this text: "made by {name}"'
        asks: tuple[tuple[str, str, list[str], str], ...] = (
            (
                "answers",
                f"What is {17 + n} times {23 - n}? Only the number.",
                [],
                str((17 + n) * (23 - n)),
            ),
            ("uses a tool", write, [], ""),
            (
                "sees a picture",
                [
                    "Read me the gate code on this note.",
                    "Which number stands on it?",
                    "What is the code on this picture?",
                ][n],
                [note.json()["id"]],
                "4172",
            ),
        )
        for what, message, images, wanted in asks:
            time.sleep(wait)
            done = _say(http, chat, message, images)
            held = done["stop"] == "final_answer" and done["brain"] == name
            if what == "uses a tool":
                made = home / "Enzo" / f"{name}.txt"
                held = held and made.is_file() and made.read_text().strip() == f"made by {name}"
            elif not scripted:
                held = held and wanted in done["text"]
            saw = {k: done[k] for k in ("text", "model", "cost_usd", "failure")}
            check(f"{name} {what}", held, saw)
            if http.get(f"/conversations/{chat}/usage").json()["total"]["cost_usd"] > MOST_USD:
                check(f"it costs under ${MOST_USD:.2f}", False)
                return
    total = http.get(f"/conversations/{chat}/usage").json()["total"]
    check("every call has a price", total["cost_usd"] is not None, total)


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m tests.real.gemini_account")
    parser.add_argument("--scripted", action="store_true", help="try the script with no AI")
    parser.add_argument("--free", action="store_true", help="a key with no billing, without Neon")
    said = parser.parse_args()
    scripted = said.scripted
    print("SCRIPTED AI: this proves nothing about Gemini" if scripted else "REAL Gemini")
    check = Checks()
    shipped = (resources.files("enzo") / "brain" / "brains.toml").read_text(encoding="utf-8")
    # A short path: the database's socket lies in it, and a Mac allows some 100 characters.
    with (
        fake_gemini.serve() if scripted else contextlib.nullcontext("") as base,
        tempfile.TemporaryDirectory(prefix="eg-", dir="/tmp") as folder,
    ):
        home, line = Path(folder), 'api_key_env = "GEMINI_API_KEY"\n'
        brains = home / "brains.toml"
        brains.write_text(
            shipped.replace(line, f'{line}base_url = "{base}"\n') if base else shipped
        )
        key = (
            fake_key("gemini") if scripted else key_from_keychain(FREE_ITEM if said.free else ITEM)
        )
        with _enzo(home, brains) as http:
            if not scripted:
                wrong = http.put("/connections/gemini", json={"api_key": fake_key("not-one")})
                check("a wrong key is refused", wrong.status_code == 422, wrong.text)
            right = http.put("/connections/gemini", json={"api_key": key})
            check("the key connects", right.status_code == 200, right.text)
            if right.status_code == 200:
                models = FREE if said.free else MODELS
                wait = WAIT_S if said.free and not scripted else 0.0
                _use(http, home, check, models, scripted=scripted, wait=wait)
                again = http.post("/connections/gemini/check").json()
                check("Check says it works", again["ok"], again)
                http.delete("/connections/gemini").raise_for_status()
                rows = {c["provider"]: c for c in http.get("/connections").json()}
                check("Disconnect forgets it", not rows["gemini"]["connected"])
        # Closed, so the database has written all it had.
        held = [str(f.relative_to(home)) for f in home.rglob("*")
                if f.is_file() and key.encode() in f.read_bytes()]  # fmt: skip
        check("the key is in no file, log or database", not held, held)
    if scripted:
        print(f"{len(fake_gemini.SIZES)} calls to the AI, the biggest {max(fake_gemini.SIZES):,}")
    print(f"\n{'all held' if not check.failed else f'{check.failed} FAILED'}")
    return min(check.failed, 1)


if __name__ == "__main__":
    sys.exit(main())
