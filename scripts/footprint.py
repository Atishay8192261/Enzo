# ruff: noqa: S101, S603, S606, S607, PLR0911, PLR0915 - a measuring script: asserts guard its own state,
# it starts Enzo's own programs, and main() reads best as one run from top to bottom.
"""Measure what an installed Enzo costs a computer: disk, memory, CPU, start time, wakeups.

Run it with the Python of the installed Enzo (it imports psutil and Enzo itself):

    "$(dirname "$(readlink -f "$(command -v enzo)")")/python" -I scripts/footprint.py

or from a clone:  cd server && uv run python -I ../scripts/footprint.py

It never touches your own Enzo: the gateway runs with its own data, state, config and Enzo folders
in a new temporary folder, its own port and its own vault key (not your keychain), and everything
it started is stopped at the end. Turns go to a small model stand-in on 127.0.0.1 that streams a
fixed reply (no account, no cost): they measure Enzo's own work, not a provider's. The search
model and the terminal app are downloaded into the temporary folder, as on a first start.

Phases: install size, cold start (first start: database set up, search model fetched), idle,
turns, the terminal app, the browser (Enzo's own browser code on example.com and a long page),
stop, warm start. Results: a JSON file and a Markdown summary in --out (printed at the end).
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import platform
import shutil
import signal
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import psutil

MB = 1024 * 1024


# ---------- sizes ----------


def size_of(path: Path) -> int:
    """Bytes on disk under ``path`` (files once, links not followed)."""
    if not path.exists():
        return 0
    if path.is_file():
        return path.stat().st_size
    total, seen = 0, set()
    for root, _dirs, files in os.walk(path):
        for name in files:
            with contextlib.suppress(OSError):
                st = os.lstat(os.path.join(root, name))
                if (st.st_dev, st.st_ino) not in seen:
                    seen.add((st.st_dev, st.st_ino))
                    total += st.st_blocks * 512 if hasattr(st, "st_blocks") else st.st_size
    return total


def biggest_packages(site: Path, top: int = 12) -> list[tuple[str, float]]:
    rows = [(p.name, size_of(p) / MB) for p in site.iterdir() if not p.name.endswith(".dist-info")]
    return sorted(rows, key=lambda r: -r[1])[:top]


def site_packages() -> Path:
    for entry in sys.path:
        if entry.endswith("site-packages") and Path(entry).is_dir():
            return Path(entry)
    msg = "no site-packages on sys.path"
    raise RuntimeError(msg)


# ---------- processes ----------


@dataclass
class Sample:
    t: float
    rss_mb: float
    uss_mb: float
    processes: int
    by_name: dict[str, float]


@dataclass
class Window:
    """Memory and CPU of a set of processes over a stretch of time."""

    seconds: float
    rss_mb_median: float
    rss_mb_peak: float
    uss_mb_median: float
    uss_mb_peak: float
    cpu_percent_avg: float
    wakeups_per_s: float | None
    processes: int
    by_name_mb: dict[str, float]


class Tree:
    """Every process this run owns: the ones it started, their children, and any process whose
    command line names the run's folder (the bundled Postgres is not a child of the gateway)."""

    def __init__(self, *marks: Path) -> None:
        self.marks = [str(m) for m in marks]
        self.top: list[psutil.Process] = []

    def processes(self) -> list[psutil.Process]:
        found: dict[int, psutil.Process] = {}
        for proc in self.top:
            with contextlib.suppress(psutil.Error):
                if proc.is_running():
                    found[proc.pid] = proc
                    for child in proc.children(recursive=True):
                        found[child.pid] = child
        for proc in psutil.process_iter(["cmdline"]):
            with contextlib.suppress(psutil.Error, TypeError):
                cmd = proc.info["cmdline"] or []
                if any(mark in part for mark in self.marks for part in cmd):
                    found.setdefault(proc.pid, proc)
                    for child in proc.children(recursive=True):
                        found.setdefault(child.pid, child)
        return list(found.values())

    def sample(self) -> Sample:
        rss = uss = 0.0
        by_name: dict[str, float] = {}
        procs = self.processes()
        for proc in procs:
            with contextlib.suppress(psutil.Error):
                r = proc.memory_info().rss
                try:
                    u = proc.memory_full_info().uss
                except (psutil.AccessDenied, AttributeError):
                    u = r
                rss += r
                uss += u
                name = kind_of(proc)
                by_name[name] = by_name.get(name, 0.0) + u / MB
        return Sample(time.monotonic(), rss / MB, uss / MB, len(procs), by_name)

    def counters(self) -> tuple[float, int | None]:
        """Total CPU seconds and context switches (a stand-in for wakeups) so far."""
        cpu, switches = 0.0, 0
        have_switches = True
        for proc in self.processes():
            with contextlib.suppress(psutil.Error):
                t = proc.cpu_times()
                cpu += t.user + t.system
                try:
                    c = proc.num_ctx_switches()
                    switches += c.voluntary + c.involuntary
                except (psutil.Error, NotImplementedError, AttributeError):
                    have_switches = False
        return cpu, switches if have_switches else None

    def watch(
        self, seconds: float, every: float = 1.0, until: Callable[[], bool] | None = None
    ) -> Window:
        start_cpu, start_sw = self.counters()
        began = time.monotonic()
        samples: list[Sample] = []
        while time.monotonic() - began < seconds and not (until and until()):
            samples.append(self.sample())
            time.sleep(every)
        samples.append(self.sample())
        elapsed = time.monotonic() - began
        end_cpu, end_sw = self.counters()
        return summarize(samples, elapsed, end_cpu - start_cpu, start_sw, end_sw)


def kind_of(proc: psutil.Process) -> str:
    try:
        name = proc.name().lower()
        cmd = " ".join(proc.cmdline()).lower()
    except psutil.Error:
        return "other"
    if "postgres" in name or "postgres" in cmd.split(" ")[0]:
        return "postgres"
    if (
        any(b in name for b in ("chrome", "chromium", "msedge", "headless_shell"))
        or "chrome" in cmd
    ):
        return "browser"
    if name in ("node",) or "playwright" in cmd:
        return "playwright driver"
    if "enzo-tui" in cmd or "enzo-tui" in name:
        return "terminal app"
    if "python" in name or "enzo" in cmd:
        return "gateway (python)"
    return name or "other"


def summarize(
    samples: list[Sample], elapsed: float, cpu_s: float, sw0: int | None, sw1: int | None
) -> Window:
    rss = [s.rss_mb for s in samples]
    uss = [s.uss_mb for s in samples]
    last = samples[-1]
    return Window(
        seconds=round(elapsed, 1),
        rss_mb_median=round(statistics.median(rss), 1),
        rss_mb_peak=round(max(rss), 1),
        uss_mb_median=round(statistics.median(uss), 1),
        uss_mb_peak=round(max(uss), 1),
        cpu_percent_avg=round(100 * cpu_s / elapsed, 2) if elapsed else 0.0,
        wakeups_per_s=round((sw1 - sw0) / elapsed, 1)
        if sw0 is not None and sw1 is not None
        else None,
        processes=last.processes,
        by_name_mb={k: round(v, 1) for k, v in sorted(last.by_name.items())},
    )


# ---------- a model stand-in (OpenAI Responses API, streaming) ----------

REPLY = "Here is a short answer. " * 60  # ~1,400 characters, streamed in pieces


def _sse(text: str) -> bytes:
    rid, mid = f"resp_{uuid.uuid4().hex[:8]}", f"msg_{uuid.uuid4().hex[:8]}"
    item = {
        "id": mid,
        "type": "message",
        "role": "assistant",
        "status": "completed",
        "content": [{"type": "output_text", "text": text, "annotations": []}],
    }
    final = {
        "id": rid,
        "object": "response",
        "created_at": 0,
        "model": "stand-in",
        "status": "completed",
        "output": [item],
        "parallel_tool_calls": True,
        "tool_choice": "auto",
        "tools": [],
        "incomplete_details": None,
        "error": None,
        "usage": {
            "input_tokens": 1000,
            "input_tokens_details": {"cached_tokens": 0},
            "output_tokens": 300,
            "output_tokens_details": {"reasoning_tokens": 0},
            "total_tokens": 1300,
        },
    }
    pieces = [text[i : i + 40] for i in range(0, len(text), 40)]
    events: list[dict[str, Any]] = [
        {"type": "response.created", "response": {**final, "status": "in_progress", "output": []}},
        {
            "type": "response.output_item.added",
            "output_index": 0,
            "item": {**item, "status": "in_progress", "content": []},
        },
        {
            "type": "response.content_part.added",
            "item_id": mid,
            "output_index": 0,
            "content_index": 0,
            "part": {"type": "output_text", "text": "", "annotations": []},
        },
    ]
    events += [
        {
            "type": "response.output_text.delta",
            "item_id": mid,
            "output_index": 0,
            "content_index": 0,
            "delta": p,
            "logprobs": [],
        }
        for p in pieces
    ]
    events += [
        {
            "type": "response.output_text.done",
            "item_id": mid,
            "output_index": 0,
            "content_index": 0,
            "text": text,
            "logprobs": [],
        },
        {
            "type": "response.content_part.done",
            "item_id": mid,
            "output_index": 0,
            "content_index": 0,
            "part": item["content"][0],
        },
        {"type": "response.output_item.done", "output_index": 0, "item": item},
        {"type": "response.completed", "response": final},
    ]
    return "".join(
        f"event: {e['type']}\ndata: {json.dumps({**e, 'sequence_number': n})}\n\n"
        for n, e in enumerate(events)
    ).encode()


class _StandIn(BaseHTTPRequestHandler):
    calls = 0

    def log_message(self, *_args: object) -> None:
        pass

    def do_GET(self) -> None:  # /v1/models, for key checks
        self._send(200, b'{"object":"list","data":[]}', "application/json")

    def do_POST(self) -> None:
        length = int(self.headers.get("content-length") or 0)
        self.rfile.read(length)
        type(self).calls += 1
        if self.path.rstrip("/").endswith("/responses"):
            self._send(200, _sse(REPLY), "text/event-stream")
        else:
            self._send(404, b'{"error":{"message":"not here"}}', "application/json")

    def _send(self, code: int, body: bytes, kind: str) -> None:
        self.send_response(code)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def brains_toml(base_url: str) -> str:
    rows = []
    for name, tier in (
        ("standin-fast", "fast"),
        ("standin", "balanced"),
        ("standin-max", "powerful"),
    ):
        rows.append(
            f'[brains.{name}]\napi = "openai-responses"\nmodel = "stand-in"\n'
            f'base_url = "{base_url}"\napi_key_env = "OPENAI_API_KEY"\ntier = "{tier}"\n'
            "recommended = true\ncontext_window = 200000\nmax_output_tokens = 16000\n"
            'limits_source = "footprint.py stand-in"\n'
        )
    return "\n".join(rows) + '\n[routing]\ndefault = "balanced"\n'


# ---------- the gateway ----------


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def enzo_command() -> list[str]:
    beside = Path(sys.executable).with_name("enzo")
    return [str(beside)] if beside.exists() else [sys.executable, "-m", "enzo.cli"]


def healthy(port: int) -> bool:
    import urllib.request  # noqa: PLC0415

    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=1) as r:
            return bool(r.status == 200)
    except OSError:
        return False


@dataclass
class Run:
    root: Path
    port: int
    env: dict[str, str]
    log: Path
    gateway: subprocess.Popen[bytes] | None = None

    def start(self, timeout: float = 600) -> float:
        began = time.monotonic()
        out = self.log.open("ab")
        self.gateway = subprocess.Popen(
            [*enzo_command(), "serve"],
            env=self.env,
            stdout=out,
            stderr=out,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
        while not healthy(self.port):
            if self.gateway.poll() is not None:
                msg = f"the gateway exited ({self.gateway.returncode}); see {self.log}"
                raise RuntimeError(msg)
            if time.monotonic() - began > timeout:
                msg = f"the gateway did not answer within {timeout:.0f} s; see {self.log}"
                raise RuntimeError(msg)
            time.sleep(0.1)
        return time.monotonic() - began

    def stop(self, tree: Tree, timeout: float = 60) -> float:
        """SIGTERM, then the seconds until every process of the run is gone."""
        assert self.gateway is not None
        began = time.monotonic()
        self.gateway.send_signal(signal.SIGTERM)
        with contextlib.suppress(subprocess.TimeoutExpired):
            self.gateway.wait(timeout)
        while time.monotonic() - began < timeout:
            left = [p for p in tree.processes() if p.pid != os.getpid()]
            if not left:
                break
            time.sleep(0.2)
        return time.monotonic() - began

    def token(self) -> str:
        return (Path(self.env["ENZO_STATE_DIR"]) / "gateway-token").read_text().strip()


def turns(run: Run, count: int) -> list[float]:
    """Send ``count`` messages through the gateway as `enzo ask` does; seconds per turn."""
    import httpx2  # noqa: PLC0415

    from enzo import ask  # noqa: PLC0415

    took = []
    headers = {"Authorization": f"Bearer {run.token()}"}
    with httpx2.Client(
        base_url=f"http://127.0.0.1:{run.port}",
        headers=headers,
        timeout=httpx2.Timeout(None, connect=15.0),
        trust_env=False,
    ) as http:
        chat = ask.chat_for(http, None)
        for n in range(count):
            began = time.monotonic()
            asked = ask.ask(
                http,
                chat,
                f"Measurement turn {n + 1}: tell me something short.",
                timezone="UTC",
                out=None,
            )
            took.append(round(time.monotonic() - began, 2))
            if asked.status != "done":
                msg = f"turn {n + 1} ended {asked.status}: {asked.reply}"
                raise RuntimeError(msg)
    return took


# ---------- the terminal app and the browser ----------


def terminal_app(run: Run, tree: Tree, seconds: float) -> dict[str, Any]:
    import pty  # noqa: PLC0415

    import httpx2  # noqa: PLC0415

    from enzo import tui  # noqa: PLC0415

    data = Path(run.env["ENZO_DATA_DIR"])
    began = time.monotonic()
    try:
        with httpx2.Client(timeout=httpx2.Timeout(120, connect=15)) as http:
            binary = tui.ensure(data, http)
    except Exception as exc:
        return {"skipped": f"terminal app not available: {exc}"}
    fetched = time.monotonic() - began
    env = {
        **run.env,
        "ENZO_GATEWAY_URL": f"http://127.0.0.1:{run.port}",
        "ENZO_API_TOKEN": run.token(),
        "TERM": "xterm-256color",
    }
    pid, fd = pty.fork()
    if pid == 0:  # the child: the terminal app on a pseudo-terminal
        os.execve(str(binary), [str(binary)], env)
    proc = psutil.Process(pid)
    alone = Tree()
    alone.top = [proc]
    reader = threading.Thread(target=_drain, args=(fd,), daemon=True)
    reader.start()
    time.sleep(3)
    window = alone.watch(seconds)
    os.kill(pid, signal.SIGTERM)
    with contextlib.suppress(ChildProcessError):
        os.waitpid(pid, 0)
    return {
        "download_s": round(fetched, 1),
        "size_mb": round(size_of(binary) / MB, 1),
        "idle": asdict(window),
    }


def _drain(fd: int) -> None:
    with contextlib.suppress(OSError):
        while os.read(fd, 65536):
            pass


BROWSER_HELPER = r"""
import asyncio, sys, time, uuid
from pathlib import Path
from enzo.browser.session import Browsers, find_browser
async def main() -> None:
    profile = Path(sys.argv[1])
    launch = find_browser()
    print("BROWSER", launch.label if launch else "Playwright's own Chromium", flush=True)
    b = Browsers(profile, headless=True)
    chat = uuid.uuid4()
    t = time.monotonic()
    s = await b.start(chat, "footprint measurement", ["example.com", "en.wikipedia.org"],
                      "https://example.com/")
    print("OPENED", round(time.monotonic() - t, 2), flush=True)
    await s.view()
    sys.stdin.readline()
    await s.goto("https://en.wikipedia.org/wiki/Python_(programming_language)")
    await s.view()
    print("LONG", flush=True)
    sys.stdin.readline()
    await b.close(chat, why="done")
asyncio.run(main())
"""


def browser(run: Run, seconds: float) -> dict[str, Any]:
    helper = subprocess.Popen(
        [sys.executable, "-I", "-c", BROWSER_HELPER, str(run.root / "browser-profile")],
        env=run.env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert helper.stdout is not None
    assert helper.stdin is not None
    tree = Tree()
    tree.top = [psutil.Process(helper.pid)]
    result: dict[str, Any] = {}
    lines = iter(helper.stdout.readline, "")
    for line in lines:
        if line.startswith("BROWSER"):
            result["browser"] = line.split(" ", 1)[1].strip()
        if line.startswith("OPENED"):
            result["open_s"] = float(line.split()[1])
            result["simple_page"] = asdict(tree.watch(seconds))
            helper.stdin.write("\n")
            helper.stdin.flush()
        if line.startswith("LONG"):
            result["long_page"] = asdict(tree.watch(seconds))
            helper.stdin.write("\n")
            helper.stdin.flush()
            break
    try:
        helper.wait(30)
    except subprocess.TimeoutExpired:
        helper.kill()
    if "open_s" not in result:
        err = helper.stderr.read() if helper.stderr else ""
        result["skipped"] = f"the browser did not start: {err.strip().splitlines()[-1:] or '?'}"
    return result


# ---------- the run ----------


@contextlib.contextmanager
def stand_in() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _StandIn)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/v1"
    finally:
        server.shutdown()


def machine() -> dict[str, Any]:
    vm = psutil.virtual_memory()
    return {
        "os": platform.platform(),
        "machine": platform.machine(),
        "cpus": psutil.cpu_count(),
        "ram_gb": round(vm.total / 1024**3, 1),
        "python": platform.python_version(),
        "user_is_root": hasattr(os, "geteuid") and os.geteuid() == 0,
    }


def sleep_assertions() -> str | None:
    """macOS: whether anything of this run keeps the Mac awake (pmset assertions)."""
    if sys.platform != "darwin":
        return None
    out = subprocess.run(
        ["pmset", "-g", "assertions"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    hits = [
        line.strip()
        for line in out.splitlines()
        if "pid" in line
        and ("python" in line.lower() or "enzo" in line.lower() or "postgres" in line.lower())
    ]
    return "\n".join(hits) or "none held by Enzo"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=Path("footprint-results"))
    parser.add_argument(
        "--idle-settle", type=float, default=60, help="seconds before idle is measured"
    )
    parser.add_argument("--idle", type=float, default=120, help="seconds of idle measured")
    parser.add_argument("--turns", type=int, default=5)
    parser.add_argument(
        "--window", type=float, default=15, help="seconds per browser and app window"
    )
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--no-terminal-app", action="store_true")
    parser.add_argument("--keep", action="store_true", help="keep the temporary folder")
    parser.add_argument(
        "--env",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="extra setting for the gateway, to compare (e.g. ENZO_EMBEDDINGS=off)",
    )
    args = parser.parse_args()

    import enzo  # noqa: PLC0415

    args.out.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="enzo-footprint-"))
    report: dict[str, Any] = {
        "enzo": enzo.__version__,
        "machine": machine(),
        "measured_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    site = site_packages()
    report["install"] = {
        "packages_mb": round(size_of(Path(sys.prefix)) / MB, 1),
        # A Python uv fetched for Enzo counts; a system one (Linux's own) does not.
        "python_mb": round(size_of(Path(sys.base_prefix)) / MB, 1)
        if "uv" in Path(sys.base_prefix).parts
        else 0,
        "python_at": sys.base_prefix,
        "biggest_mb": biggest_packages(site),
    }
    print(f"Enzo {enzo.__version__}: measuring in {root} (log: {root / 'gateway.log'})", flush=True)

    from enzo.accounts.vault import generate_key  # noqa: PLC0415

    with stand_in() as base_url:
        brains = root / "brains.toml"
        brains.write_text(brains_toml(base_url))
        port = free_port()
        env = {k: v for k, v in os.environ.items() if not k.startswith("ENZO_")}
        env.update(
            {
                "ENZO_DATA_DIR": str(root / "data"),
                "ENZO_STATE_DIR": str(root / "state"),
                "ENZO_CONFIG_DIR": str(root / "config"),
                "ENZO_WORKSPACE_DIR": str(root / "Enzo"),
                "ENZO_PORT": str(port),
                "ENZO_VAULT_KEY": generate_key(),
                "ENZO_UPDATE_CHECK": "off",
                "ENZO_NOTIFY": "0",
                "ENZO_BRAINS_CONFIG": str(brains),
                "ENZO_USE_ENV_KEYS": "1",
                "OPENAI_API_KEY": "footprint-stand-in",
            }
        )
        env.update(dict(item.split("=", 1) for item in args.env))
        report["settings"] = args.env
        run = Run(root, port, env, root / "gateway.log")
        from enzo.bundled_db import pgdata  # noqa: PLC0415 - as root it is outside the data folder

        database = pgdata(root / "data")
        tree = Tree(root, database)
        try:
            print("cold start…", flush=True)
            cold = run.start()
            assert run.gateway is not None
            tree.top = [psutil.Process(run.gateway.pid)]
            report["cold_start_s"] = round(cold, 1)
            print(f"  answered after {cold:.1f} s; settling {args.idle_settle:.0f} s", flush=True)
            report["settle"] = asdict(tree.watch(args.idle_settle))
            print(f"idle {args.idle:.0f} s…", flush=True)
            report["idle"] = asdict(tree.watch(args.idle))
            report["sleep_assertions"] = sleep_assertions()
            if args.turns:
                print(f"{args.turns} turns…", flush=True)
                took: list[float] = []
                done = threading.Event()

                def go() -> None:
                    try:
                        took.extend(turns(run, args.turns))
                    finally:
                        done.set()

                worker = threading.Thread(target=go)
                worker.start()
                window = tree.watch(600, every=0.25, until=done.is_set)
                worker.join()
                report["turns"] = {
                    "count": len(took),
                    "seconds_each": took,
                    "stand_in_calls": _StandIn.calls,
                    "during": asdict(window),
                    "after": asdict(tree.watch(args.window)),
                }
            if not args.no_terminal_app:
                print("terminal app…", flush=True)
                report["terminal_app"] = terminal_app(run, tree, args.window)
            if not args.no_browser:
                print("browser…", flush=True)
                report["browser"] = browser(run, args.window)
            data = root / "data"
            report["data_mb"] = (
                {p.name: round(size_of(p) / MB, 1) for p in sorted(data.iterdir())}
                if data.exists()
                else {}
            )
            if not database.is_relative_to(data):
                report["data_mb"]["postgres"] = round(size_of(database) / MB, 1)
            report["data_mb_total"] = round(sum(report["data_mb"].values()), 1)
            print("stop…", flush=True)
            report["stop_s"] = round(run.stop(tree), 1)
            print("warm start…", flush=True)
            report["warm_start_s"] = round(run.start(), 1)
            tree.top = [psutil.Process(run.gateway.pid)]
            report["warm_settled"] = asdict(tree.watch(args.window))
            run.stop(tree)
        finally:
            if run.gateway and run.gateway.poll() is None:
                run.stop(tree)
            for proc in tree.processes():  # anything left: stop it
                with contextlib.suppress(psutil.Error):
                    proc.kill()
            shutil.copy(run.log, args.out / "gateway.log") if run.log.exists() else None
            if not args.keep:
                shutil.rmtree(root, ignore_errors=True)
                if not database.is_relative_to(root):  # root's database: /var/lib/enzo-db/<id>
                    shutil.rmtree(database.parent, ignore_errors=True)

    (args.out / "footprint.json").write_text(json.dumps(report, indent=2))
    summary = markdown(report)
    (args.out / "footprint.md").write_text(summary)
    print(summary)
    print(f"\nSaved: {args.out / 'footprint.json'} and {args.out / 'footprint.md'}")
    return 0


def markdown(r: dict[str, Any]) -> str:
    m = r["machine"]
    lines = [
        f"# Enzo {r['enzo']} footprint, {r['measured_at']}",
        "",
        f"{m['os']} · {m['machine']} · {m['cpus']} CPUs · {m['ram_gb']} GB RAM"
        f"{' · run as root' if m['user_is_root'] else ''}"
        f"{' · ' + ', '.join(r['settings']) if r.get('settings') else ''}",
        "",
        "| What | Value |",
        "|---|---|",
    ]

    def row(k: str, v: object) -> None:
        lines.append(f"| {k} | {v} |")

    i = r["install"]
    python = (
        f"Python {i['python_mb']} MB"
        if i["python_mb"]
        else f"system Python at {i['python_at']}, not counted"
    )
    row("Installed packages", f"{i['packages_mb']} MB (+ {python})")
    row("Biggest packages (MB)", ", ".join(f"{n} {s:.0f}" for n, s in i["biggest_mb"][:6]))
    row("Data after the run", f"{r.get('data_mb_total')} MB {r.get('data_mb')}")
    row("Cold start (first ever)", f"{r.get('cold_start_s')} s")
    row("Warm start", f"{r.get('warm_start_s')} s")
    row("Stop", f"{r.get('stop_s')} s")
    for key, label in (("idle", "Idle"), ("warm_settled", "Just after warm start")):
        if w := r.get(key):
            row(
                f"{label}: memory (USS / RSS median)",
                f"{w['uss_mb_median']} / {w['rss_mb_median']} MB, {w['processes']} processes",
            )
            row(
                f"{label}: by process (USS MB)",
                ", ".join(f"{k} {v}" for k, v in w["by_name_mb"].items()),
            )
            row(f"{label}: CPU avg, wakeups/s", f"{w['cpu_percent_avg']} %, {w['wakeups_per_s']}")
    if t := r.get("turns"):
        d = t["during"]
        row("Turns (stand-in model)", f"{t['count']} turns, {t['seconds_each']} s each")
        row(
            "During turns: memory peak (USS / RSS)",
            f"{d['uss_mb_peak']} / {d['rss_mb_peak']} MB, CPU avg {d['cpu_percent_avg']} %",
        )
        row("After turns: memory (USS median)", f"{t['after']['uss_mb_median']} MB")
    if a := r.get("terminal_app"):
        if "skipped" in a:
            row("Terminal app", a["skipped"])
        else:
            row(
                "Terminal app",
                f"{a['size_mb']} MB, download {a['download_s']} s, "
                f"idle USS {a['idle']['uss_mb_median']} MB, CPU {a['idle']['cpu_percent_avg']} %",
            )
    if b := r.get("browser"):
        if "skipped" in b:
            row("Browser", b["skipped"])
        else:
            row("Browser", f"{b['browser']}, opened in {b['open_s']} s")
            for key, label in (
                ("simple_page", "example.com"),
                ("long_page", "long Wikipedia page"),
            ):
                w = b[key]
                row(
                    f"Browser on {label} (USS / RSS peak)",
                    f"{w['uss_mb_peak']} / {w['rss_mb_peak']} MB, {w['processes']} processes",
                )
    if r.get("sleep_assertions") is not None:
        row("Keeps the Mac awake?", r["sleep_assertions"])
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    sys.exit(main())
