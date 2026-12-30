"""Gemini on the person's own Google credit, with a stop that holds.

Every call of every Enzo in the run goes through a meter on this computer. Only the meter has the
key: it reads it from the Mac's Keychain and adds it to the calls it lets through, so no Enzo, file,
log or command line ever holds it. It adds up what each call really cost, from the tokens Google
says it used, and keeps the sum in ``spent.jsonl``, so a run that is started again goes on
counting. Before a call it sets aside the most that call could cost. When that would pass the
total, the call is not made: the run stops under it, never over.
"""

import json
import re
import secrets
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from typing import Any

import httpx2

from enzo.brain.adapters.gemini_brain import BASE_URL, _usage
from enzo.brain.config import BrainConfig, load_config
from enzo.brain.pricing import cost_usd

ITEM = "enzo-gemini-test"
#: Set for every test of a run that goes through the meter.
METERED = "REAL_TESTS_METERED"
#: What the person types once, in a terminal: it asks for the key and shows nothing.
ADD_KEY = 'security add-generic-password -U -a "$USER" -s {} -w'
#: A key of a project with no billing, for gemini_account --free. Never the paid one.
FREE_ITEM = "enzo-gemini-free"
OVER = "The money set for this run is used up."


def key_from_keychain(item: str = ITEM) -> str:
    """It never leaves this process."""
    if sys.platform != "darwin":
        sys.exit("The Gemini key is read from a Mac's Keychain, and this is not a Mac.")
    found = subprocess.run(  # noqa: S603 - the Mac's own command, nothing typed in it
        ["/usr/bin/security", "find-generic-password", "-s", item, "-w"],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    if found.returncode != 0 or not found.stdout.strip():
        sys.exit(
            f"No key named {item} in the Keychain. In a terminal, once:\n  {ADD_KEY.format(item)}"
        )
    return found.stdout.strip()


def brains_file(meter: str) -> str:
    """Enzo's own brains file with only its Gemini models, just as people get them: Auto picks
    among them."""
    shipped = (resources.files("enzo") / "brain" / "brains.toml").read_text(encoding="utf-8")
    marks = ("# ---------- Anthropic", "# ---------- Google (Gemini)", "# ---------- Routing")
    first, ours, last = (shipped.index(m) for m in marks)
    key = 'api_key_env = "GEMINI_API_KEY"\n'
    gemini = shipped[ours:last].replace(key, f'{key}base_url = "{meter}"\n')
    # None of Gemini's is made for one task: each goes by its tier.
    routing = re.sub(r"^\[routing\.made_for\].*?(?=^\[)", "", shipped[last:], flags=re.M | re.S)
    return shipped[:first] + gemini + routing


class Meter:
    def __init__(self, key: str, ledger: Path, total: float, *, base: str = BASE_URL) -> None:
        self._key, self._ledger, self.total, self._base = key, ledger, total, base
        self._lock = threading.Lock()
        self._aside = 0.0
        self.spent = sum(line["usd"] for line in self.lines())
        #: A call was not made because of the total.
        self.over = False
        self.address = ""
        self._prices: dict[str, BrainConfig] = {}
        self._http = httpx2.Client(timeout=httpx2.Timeout(300, connect=15))

    def lines(self) -> list[dict[str, Any]]:
        if not self._ledger.exists():
            return []
        return [json.loads(line) for line in self._ledger.read_text().splitlines() if line]

    @contextmanager
    def running(self, folder: Path) -> Iterator[Path]:
        """Gives the brains file for the Enzos of this run."""
        meter = self
        #: Without it another program here could spend the credit.
        door = secrets.token_urlsafe(16)

        class Door(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                meter.pass_on(self, door)

            def log_message(self, format: str, *args: object) -> None:
                """Quiet."""

        server = ThreadingHTTPServer(("127.0.0.1", 0), Door)
        self.address = f"http://127.0.0.1:{server.server_port}/{door}"
        file = folder / "brains.toml"
        file.write_text(brains_file(self.address), encoding="utf-8")
        config = load_config(file)
        self._prices = {b.model: b for b in config.brains.values()}
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield file
        finally:
            server.shutdown()
            server.server_close()
            self._http.close()

    def problem(self) -> str:
        """What would stop every test: a key or a model name Google does not take. Free to ask."""
        for model in self._prices:
            try:
                answer = self._http.get(
                    f"{self._base}/models/{model}", headers={"x-goog-api-key": self._key}
                )
            except httpx2.HTTPError as exc:
                return f"Google can't be reached ({type(exc).__name__})"
            if answer.status_code != 200:
                said = answer.json().get("error", {}) if "json" in str(answer.headers) else {}
                return f"{model}: HTTP {answer.status_code}, {said.get('message', 'no details')}"
        return ""

    # ---------- one call ----------

    def pass_on(self, call: BaseHTTPRequestHandler, door: str) -> None:
        body = call.rfile.read(int(call.headers.get("content-length") or 0))
        found = re.fullmatch(rf"/{door}/models/([\w.-]+):(\w+)(\?alt=sse)?", call.path)
        brain = self._prices.get(found[1]) if found else None
        if found is None or brain is None or found[2] not in ("streamGenerateContent",
                                                              "countTokens"):  # fmt: skip
            return _answer(call, 404, "The meter does not know this call.")
        if found[2] == "countTokens":  # free
            self._send(call, body, lambda _used: None)
            return None
        most = self._most(brain, body)
        with self._lock:
            if self.spent + self._aside + most > self.total:
                self.over = True
                return _answer(call, 402, OVER)
            self._aside += most
        cost: float | None = None

        def used(usage: dict[str, Any]) -> None:
            nonlocal cost
            cost = cost_usd(_usage(usage), brain.pricing)

        refused = False
        try:
            refused = self._send(call, body, used)
        finally:
            # Cut off, or no count came: as if it cost the most it could.
            paid = cost if cost is not None else 0.0 if refused else most
            with self._lock:
                self._aside -= most
                self.spent += paid
                at = datetime.now(UTC).isoformat(timespec="seconds")
                line = {"at": at, "model": brain.model, "usd": round(paid, 6),
                        "sure": cost is not None or refused}  # fmt: skip
                with self._ledger.open("a", encoding="utf-8") as file:
                    file.write(json.dumps(line) + "\n")
        return None

    def _most(self, brain: BrainConfig, body: bytes) -> float:
        """No text has more tokens than bytes, and a reply no more than were asked for."""
        out = json.loads(body).get("generationConfig", {}).get("maxOutputTokens")
        out = out or brain.max_output_tokens
        assert out is not None
        assert brain.pricing is not None
        rates = brain.pricing.rates
        return float((len(body) * rates.input + out * rates.output) / 1_000_000)

    def _send(
        self, call: BaseHTTPRequestHandler, body: bytes, used: Callable[[dict[str, Any]], None]
    ) -> bool:
        """True: Google refused it, which costs nothing."""
        path = call.path.split("/", 2)[2]
        headers = {"x-goog-api-key": self._key, "content-type": "application/json"}
        try:
            with self._http.stream(
                "POST", f"{self._base}/{path}", content=body, headers=headers
            ) as came:
                call.send_response(came.status_code)
                kind = came.headers.get("content-type", "application/json")
                call.send_header("content-type", kind)
                call.end_headers()
                listening = True
                for line in came.iter_lines():
                    if line.startswith("data:") and "usageMetadata" in line:
                        used(json.loads(line[5:])["usageMetadata"])
                    if listening:
                        try:
                            call.wfile.write(f"{line}\n".encode())
                            call.wfile.flush()
                        except OSError:  # Enzo hung up; Google still says what it used
                            listening = False
                return came.status_code != 200
        except httpx2.ConnectError:  # nothing went out
            _answer(call, 503, "Gemini can't be reached.")
            return True
        except httpx2.HTTPError:  # cut off on the way: it may have cost something
            return False


def told(ledger: Path) -> str:
    """What was spent so far, by model."""
    lines = [json.loads(x) for x in ledger.read_text().splitlines()] if ledger.exists() else []
    by_model = dict[str, tuple[int, float]]()
    for line in lines:
        calls, usd = by_model.get(line["model"], (0, 0.0))
        by_model[line["model"]] = (calls + 1, usd + line["usd"])
    parts = [f"{m}: {n} calls, ${usd:.2f}" for m, (n, usd) in sorted(by_model.items())]
    return "; ".join(parts) or "nothing"


def _answer(call: BaseHTTPRequestHandler, status: int, words: str) -> None:
    call.send_response(status)
    call.send_header("content-type", "application/json")
    call.end_headers()
    call.wfile.write(json.dumps({"error": {"code": status, "message": words}}).encode())
