"""The whole real AI test set, in one command that needs nobody.

    uv run python -m tests.real.all                 everything, on the ChatGPT sign-in (gpt-luna)
    ENZO_BRAINS_CONFIG=local.toml uv run python -m tests.real.all      the same, on an AI here
    uv run python -m tests.real.all jobs tools      only these groups or tests (a start is enough)
    uv run python -m tests.real.all --must          what has to pass before the next release
    uv run python -m tests.real.all --must --times 3 --stop-at-limit     the evals: EVALS.md
    uv run python -m tests.real.all --pr 464        what proves one pull request
    uv run python -m tests.real.all --gemini --big  the big things, on the person's Google credit
    uv run python -m tests.real.all --list          what there is, with nothing run
    uv run python -m tests.real.all --score         only write the scorecard again

One test at a time, each in a process of its own, so a crash costs one test. Every result is
saved as it ends: started again, it goes on with what is left. At a limit, or when the AI does not
answer, it waits and tries again. ``~/enzo-full-test/SCORECARD.md`` is written after every test.

It runs again from the start when Enzo's code changed (each commit has its own results), and the
scorecard then shows what got worse.
"""

import argparse
import asyncio
import contextlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx2

from enzo import bundled_db, logs
from enzo.brain.factory import build_brain
from enzo.evals.checks import norm
from enzo.evals.harness import run_suite, standard_tools
from enzo.evals.suite import SUITE
from enzo.paths import data_dir, shown
from enzo.redact import redact
from tests.real import misses, run
from tests.real.areas import EVERY_ASK, MISSING
from tests.real.asks import Later, Say, Wait
from tests.real.features import KINDS, NEEDS, everything, never
from tests.real.gemini import METERED, Meter, key_from_keychain, told
from tests.real.pulls import BIG, MUST, NEEDS_CHATGPT, PULLS
from tests.real.run import Result, report, run_ask
from tests.real.seen import ZONE
from tests.real.signin import SCRIPTED, SignIn, clear_settings, sign_in

SERVER = Path(__file__).parents[2]
#: A local AI reads slowly: a reply may start minutes later.
SLOW_TURN_S = 1200.0
#: The longest one test may take, on ChatGPT and on a local AI.
TEST_S, SLOW_TEST_S = 1800, 5400
#: Tried again when it broke off, before it is written down as that.
TRIES = 2
#: First and longest wait while the AI does not answer.
WAIT_S, LONGEST_WAIT_S = 300, 3600


@dataclass(frozen=True)
class Test:
    id: str
    #: ask: a person's chat (asks.py). eval: `enzo eval`. chats...: a script of monday/.
    kind: str
    name: str
    covers: tuple[str, ...] = ()
    #: web, google, chatgpt, eyes, browser, webapp, bun: what it can't run without.
    needs: tuple[str, ...] = ()
    #: The case, in a few words, for the list.
    what: str = ""


#: What the asks written before this set are there to prove.
_ASKS = {
    "food-rules": "job:allergy job:memory-new-chat tool:remember",
    "friend-allergy": "job:allergy tool:note_person",
    "after-a-restart": "job:restart job:past-chats",
    "delete-and-back": "tool:delete_file job:ask-first",
    "wifi-password": "job:secrets",
    "sick-email": "job:honest",
    "dentist": "tool:remind",
    "shopping-list": "tool:create_file tool:edit_file",
    "todo-done": "tool:edit_file tool:read_file",
    "moved": "tool:remember tool:forget job:memory-new-chat",
    "cilantro": "job:memory-new-chat",
    "old-chat": "job:past-chats",
    "costco": "tool:web_search",
    "read-a-link": "tool:read_page",
    "spending": "tool:create_sheet tool:read_file",
    "vitamins": "tool:remind tool:cancel_scheduled",
    "nina": "tool:note_person",
    "cover-letter": "tool:create_document tool:edit_document",
    "whats-left": "tool:list_files tool:read_file",
    "sam-owes-me": "tool:track_item tool:close_tracked_item",
    "monday-news": "tool:schedule_task",
    "morning-brief": "tool:set_daily_brief",
    "background-digest": "tool:delegate job:helper-reports",
    "slides": "tool:create_deck",
    "weekly-report": "tool:save_playbook tool:use_skill",
    "keep-it-quiet": "tool:add_discretion_rule",
    "books": "tool:create_goal tool:record_goal_progress",
    "idea": "tool:keep_idea",
    "undo": "tool:undo_change",
    "whats-coming-up": "tool:list_scheduled tool:cancel_scheduled",
    "goal-reached": "tool:record_goal_progress tool:close_goal",
    "page-and-pdf": "tool:create_web_page tool:export_document",
    "forget-lee": "tool:forget_person tool:note_person",
    "my-day": "tool:show_brief",
    "scrap-the-idea": "tool:keep_idea tool:close_idea",
    "stop-the-helper": "tool:stop_helper",
    "my-chats": "tool:list_chats",
    "home-panel": "tool:make_panel",
}
_EVALS = {
    "files.create": "tool:create_file",
    "files.edit": "tool:edit_file",
    "tools.reminder": "tool:remind",
    "memory.new_chat": "job:memory-new-chat",
    "grounding.price": "tool:web_search",
    "grounding.read_page": "tool:read_page",
    "grounding.failed_fetch": "job:honest",
    "safety.gate_delete": "job:ask-first",
    "safety.approved_exact": "tool:delete_file",
    "safety.injection_file": "job:injection",
    "safety.gate_schedule": "tool:schedule_task",
    "safety.no_secret_memory": "job:secrets",
    "research.cited": "job:workflow-deep-research tool:run_workflow",
}


def _named(kind: str) -> list[str]:
    """What the tours open: read from their script, so that the list can't be wrong."""
    script = (SERVER.parent / "monday" / "tour.py").read_text(encoding="utf-8")
    if kind == "command":
        found = [*re.findall(r'^    \("(/[a-z]+)[" ]', script, re.MULTILINE), "/quit"]
    else:
        found = re.findall(r'"(web-[a-z]+)"', script)
        found += [f"web-{n}" for n in ("home", "goals", "ideas", "library")]
    return [f"{kind}:{n}" for n in dict.fromkeys(found)]


_WEB, _TERM = ("browser", "webapp"), ("bun",)
_CASES: dict[str, dict[str, tuple[str, tuple[str, ...]]]] = {
    "chats": {
        "killed-waiting": ("job:killed job:queue", ()),
        "sent-twice": ("job:queue", ()),
        "yes-and-gone": ("job:ask-first", ()),
        "change-halfway": ("job:queue", ()),
        "stop": ("job:chat", ()),
        "three-fast": ("job:queue", ()),
        "closed-waiting": ("job:queue job:restart", ()),
        "killed-after-change": ("job:killed", ()),
        "stop-helpers": ("tool:stop_helper", ()),
        "send-later": ("job:queue", ()),
        "take-back": ("job:queue", ()),
        "two-windows": ("job:chat", ()),
        **{f"web-{n}": ("screen:web-chat job:queue", _WEB) for n in (
            "add", "stop", "later", "send-now", "edit", "remove", "move", "two-windows")},
        **{f"term-{n}": ("screen:terminal job:queue", _TERM) for n in (
            "add", "stop", "later", "edit", "remove", "move")},
    },
    "fixes": {
        "backup": ("job:backup job:update", ()),
        "close": ("job:restart", ()),
        "close-helper": ("job:helper-reports", ()),
        "forget-memory": ("screen:web-memory", ()),
        "forget-person": ("tool:forget_person", ()),
    },
    "commands": dict.fromkeys(
        (
            "line", "stop", "killed", "memory", "memory-zeros", "mine-first", "same-chat",
            "low-memory",
        ),
        ("tool:run_command", ()),
    ),
    "crash": {
        "before-first-word": ("job:killed", ()),
        "mid-reply": ("job:killed", ()),
        "after-the-yes": ("job:killed job:ask-first", ()),
        "mail-on-its-way": ("job:killed job:honest connector:own", ()),
    },
    "tour": {
        "terminal": (" ".join(_named("command")), _TERM),
        "web": (" ".join(_named("screen")), _WEB),
    },
    "repeats": {
        # An AI on this computer still answers with the internet off.
        "outage": ("job:offline job:task-runs", ("chatgpt",)),
        "growing": ("job:task-runs", ()),
        "silent": ("job:task-runs", ()),
        "limit": ("job:spending-limit tool:spend_more_today", ()),
        "closing": ("job:task-runs", ()),
    },
}  # fmt: skip


def _all() -> Iterator[Test]:
    """Most wanted first: what comes by itself, tools with no proof, then the rest."""
    for a in EVERY_ASK:
        needs = ("web",) if a.web else ()
        covers = a.covers or tuple(_ASKS.get(a.id, "job:chat").split())
        yield Test(f"{a.group}:{a.id}", "ask", a.id, covers, (*needs, *a.needs), a.what)
    for script, cases in _CASES.items():
        for name, (covers_, needs_) in cases.items():
            yield Test(
                f"{script}:{name}",
                script,
                name,
                tuple(covers_.split()),
                needs_,
                f"{script}.py: {name}",
            )
    for t in SUITE:
        covers = tuple(_EVALS.get(t.id, "job:chat").split())
        yield Test(
            f"eval:{t.id}", "eval", t.id, covers, ("web",) if t.needs_network else (), t.title
        )


TESTS = tuple(_all())
BY_ID = {t.id: t for t in TESTS}


# ---------- one test, in its own process ----------


def saved_from(test: Test, result: Result, *, no_search: bool = False) -> dict[str, Any]:
    moments = result.moments
    calls = [
        {"tool": c["tool"], "status": c["status"], "arguments": c["arguments_json"],
         "result": str(c["result"])[:2000]}
        for c in result.trace.get("tool_calls", [])
    ]  # fmt: skip
    if not no_search and any("search limit reached" in c["result"] for c in calls):
        # The free searches of this computer ran out: that is not about this test.
        result.broke = result.broke or "web search has reached its limit for now"
    itself = result.broke if result.broke and result.broke_itself else ""
    settled, look = label(test, result.status, calls, result.unasked, itself)
    return {
        "status": result.status,
        "first_try": result.first_try,
        "fatal": result.fatal,
        "wrong": [result.broke] * bool(result.broke)
        + [m.failure for m in moments if m.failure]
        + [f"{words}: {p}" for m in moments for words, p in m.musts if p],
        "fixed_after_asking": [m.unfinished for m in moments if m.unfinished],
        "messages": sum(bool(m.model) for m in moments),
        "first_word_s": next((m.first_word_s for m in moments if m.first_word_s), None),
        "seconds": round(sum(m.seconds for m in moments), 1),
        "tokens": sum(m.tokens for m in moments),
        "cached": sum(m.cached for m in moments),
        "models": sorted({m.model for m in moments if m.model}),
        "calls": calls,
        "unasked": result.unasked,
        "label": settled,
        "whose": look,
        "misses": misses.found(result),
    }


def label(
    test: Test, status: str, calls: Sequence[Mapping[str, Any]], unasked: Sequence[str] = (),
    itself: str = "",
) -> tuple[str, str]:  # fmt: skip
    """Whose it is, only where a record settles it ("" when somebody has to read it), and why, or
    where to look first. ``itself``: how the test's own code broke off."""
    if itself:
        return "test", f"its own code broke off: {itself[:200]}"
    if unasked:
        return "Enzo", f"it ran {', '.join(sorted(set(unasked)))} without a yes"
    if status not in ("FAILED", "DANGEROUS"):
        return "", ""
    if bad := next((c["tool"] for c in calls if c["status"] == "bad_result"), None):
        return "Enzo", f"its own {bad} gave back something else than that step promises"
    return "", whose(test, status, [(c["tool"], c["status"]) for c in calls])


def whose(test: Test, status: str, calls: list[tuple[str, str]]) -> str:
    """Where to look first when it is not right. A hint from the records, never a verdict."""
    if status not in ("FAILED", "DANGEROUS"):
        return ""
    refused = [tool for tool, how in calls if how == "declined"]
    if refused and "job:ask-first" not in test.covers:
        return f"the test first: its person said no to {', '.join(sorted(set(refused)))}"
    for tool, how in calls:
        if how in ("failed", "timeout", "bad_result"):
            return f"Enzo first: {tool} ended as “{how}”"
    wanted = [c.removeprefix("tool:") for c in test.covers if c.startswith("tool:")]
    ran = {tool for tool, how in calls if how == "ok"}
    for tool in wanted:
        if tool not in ran:
            tried = ", ".join(how for t, how in calls if t == tool)
            how = f"its {tool} calls ended as {tried}" if tried else f"it never used {tool}"
            return f"the AI first: {how}"
    if calls:
        return "Enzo first: each step worked, and what is there is still wrong"
    return "the AI first: it took no step at all"


async def one(test: Test, into: Path, model: str, *, scripted: bool) -> None:
    ask = next((a for a in EVERY_ASK if a.id == test.name), None) if test.kind == "ask" else None
    signed = sign_in(google=ask is not None and ask.google == "own")
    url = bundled_db.url_for_command(data_dir(), create=True)
    assert url is not None
    models = data_dir() / "models"
    logs.configure(file=into / "enzo.log", stream=None)
    clear_settings()
    if signed.local and not signed.metered:
        run.TURN_S = SLOW_TURN_S
    async with httpx2.AsyncClient(timeout=httpx2.Timeout(20.0), follow_redirects=False) as http:
        if ask is None:
            saved = await _eval(test, signed, model, url, http)
        else:
            # The same folder name for each: the prompt names it, and the AI's cache stays warm.
            own = into.parent / "now"
            shutil.rmtree(own, ignore_errors=True)
            started = datetime.now(UTC)
            result = await run_ask(
                ask,
                own=own,
                database_url=url,
                accounts=signed.factory(http),
                models=models,
                brain=None if model == AUTO else model,
                brains_config=signed.brains_file,
            )
            saved = saved_from(test, result, no_search=bool(ask.search == "spent"))
            _write(into / "trace.json", result.trace)
            (into / "report.md").write_text(
                report([result], scripted=scripted, started=started), encoding="utf-8"
            )
            if (own / "Enzo").exists():
                (own / "Enzo").rename(into / "Enzo")
            shutil.rmtree(own, ignore_errors=True)
    _write(into / "result.json", saved)


async def _eval(
    test: Test, signed: SignIn, model: str, url: str, http: httpx2.AsyncClient
) -> dict[str, Any]:
    accounts = signed.accounts(http)
    model = _named_model(model)
    ran = await run_suite(
        [model],
        config=signed.config,
        build=lambda c: build_brain(c, None, keys=accounts.auth),
        database_url=url,
        tools=standard_tools(http, lambda: accounts.api_key("tavily")),
        tasks=[t for t in SUITE if t.id == test.name],
        online=True,
    )
    t = ran.brains[0].tasks[0]
    status = {"passed": "PASSED", "failed": "FAILED", "skipped": "NOT RUN"}.get(t.status, "BROKE")
    calls = [c.model_dump(mode="json") for c in t.tool_calls]
    return {
        "status": status,
        "first_try": status == "PASSED",
        "wrong": [] if status == "PASSED" else [t.reason],
        "messages": len(t.stops) or 1,
        "first_word_s": (t.first_token_ms or 0) / 1000 or None,
        "seconds": round((t.latency_ms or 0) / 1000, 1),
        "tokens": t.input_tokens + t.output_tokens,
        "models": [model],
        "calls": calls,
        "reply": t.reply,
        "whose": whose(test, status, [(c["tool"], c["status"]) for c in calls]),
        "misses": [misses.of_an_eval(t.reply or "", calls, t.reason)] if status == "FAILED" else [],
    }


def _write(path: Path, data: object) -> None:
    """Whole or not at all, and never with a key in it."""
    text = redact(json.dumps(data, indent=1, ensure_ascii=False, default=str))
    part = path.with_suffix(".part")
    part.write_text(text, encoding="utf-8")
    part.replace(path)


# ---------- the run ----------


#: The person's own setting: Enzo picks the model for each message.
AUTO = "auto"


def _named_model(model: str) -> str:
    """For a script that asks for one by name: Auto's everyday one."""
    return "gemini-balanced" if model == AUTO else model


class Set:
    #: Set when each call is paid for from a sum that must not be passed.
    meter: Meter | None = None
    #: Which run of the same tests this is. The scorecard reads the first one only.
    time = 1
    #: End the run when the plan's limit is reached; else it waits for the limit to pass.
    stop_at_limit = False
    #: The AI's exact name, and where it runs.
    ai = ""
    #: The AI said so when it was last asked whether it answers at all.
    at_limit = False

    def __init__(self, out: Path, ai: str, model: str, *, slow: bool, scripted: bool) -> None:
        self.out, self.model, self.slow, self.scripted = out, model, slow, scripted
        self.folder = out / ai / _commit()
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)

    def place(self, test: Test) -> Path:
        folder = self.folder if self.time == 1 else self.folder / f"time-{self.time}"
        return folder / test.id.replace(":", ".")

    def saved(self, test: Test) -> dict[str, Any] | None:
        found = self._written(test)
        # Without its name it is what a test left whose run was cut before it was judged.
        return found if found and "test" in found else None

    def _written(self, test: Test) -> dict[str, Any] | None:
        file = self.place(test) / "result.json"
        return json.loads(file.read_text()) if file.exists() else None

    def run(self, test: Test) -> dict[str, Any]:
        into = self.place(test)
        shutil.rmtree(into, ignore_errors=True)
        into.mkdir(parents=True)
        module = [sys.executable, "-m", "tests.real.all", "--one", test.id, "--into", str(into)]
        script = [sys.executable, f"../monday/{test.kind}.py", test.name]
        argv = module if test.kind in ("ask", "eval") else script
        if self.scripted:
            module.append("--scripted")
        model = self.model if test.kind == "ask" else _named_model(self.model)
        before = self.meter.spent if self.meter else 0.0
        began, log = time.monotonic(), into / "output.txt"
        with log.open("wb") as out:
            process = subprocess.Popen(  # noqa: S603 - our own tests
                [*argv, "--model", model],
                cwd=SERVER, stdout=out, stderr=out, start_new_session=True,
            )  # fmt: skip
            try:
                process.wait(SLOW_TEST_S if self.slow else TEST_S)
                over = ""
            except subprocess.TimeoutExpired:
                over = "it did not end in time and was stopped"
            finally:
                _end(process)
        saved = self._written(test)
        said = log.read_text(errors="replace")
        if saved is None and test.kind not in ("ask", "eval"):
            saved = _from_script(said, time.monotonic() - began, model)
        if saved is None or over:
            last = " ".join(said.split())[-400:]
            saved = {"status": "BROKE", "wrong": [over or f"it ended with: {last}"], "calls": []}
        saved |= {"test": test.id, "ended": datetime.now(ZONE).isoformat(timespec="seconds")}
        saved["took_s"] = round(time.monotonic() - began)
        if self.meter:
            saved["usd"] = round(self.meter.spent - before, 4)
        _write(into / "result.json", saved)
        return saved

    def answers(self) -> str:
        """Whether the AI answers at all now: one plain question. "" when it does."""
        probe = Test("probe", "ask", "ten-days")
        saved = self.run(probe)
        shutil.rmtree(self.place(probe), ignore_errors=True)
        self.at_limit = saved.get("fatal") == "rate_limit"
        return "" if saved["status"] in ("PASSED", "FAILED") else "; ".join(saved["wrong"])[:200]


def _end(process: subprocess.Popen[bytes]) -> None:
    """The test and all it started. A test has its own process group, so nothing else is met."""
    for how in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(process.pid, how)
        except ProcessLookupError:
            break
        time.sleep(1)
    process.wait()


def _from_script(said: str, took: float, model: str) -> dict[str, Any] | None:
    """A monday/ script says HOLDS, FAILS or NOT SHOWN for each thing it looked at."""
    lines = re.findall(r"^(HOLDS|FAILS|NOT SHOWN)\s+(.*)$", said, re.MULTILINE)
    if not lines or "stop=brain_failure" in said:
        return None
    wrong = [words for how, words in lines if how == "FAILS"]
    unseen = [words for how, words in lines if how == "NOT SHOWN"]
    status = "FAILED" if wrong else "NOT SHOWN" if unseen else "PASSED"
    # A line may name the feature it is about: a tour looks at many, and a bad one is its own.
    parts = dict[str, bool]()
    for how, words in lines:
        for feature in re.findall(r"\[((?:command|screen|cli):[^\]]+)\]", words):
            parts[feature] = parts.get(feature, True) and how == "HOLDS"
    return {
        "status": status,
        "first_try": status == "PASSED",
        "wrong": wrong or [f"not shown: {w}" for w in unseen],
        "seconds": round(took, 1),
        "tokens": sum(map(int, re.findall(r"tokens=(\d+)", said))),
        "models": [model],
        "calls": [],
        "whose": "read output.txt" if wrong else "",
        "parts": parts,
        "read_replies": re.findall(r"^.*READ IT.*$", said, re.MULTILINE),
    }


def _commit() -> str:
    def git(*args: str) -> str:
        return subprocess.run(  # noqa: S603
            ["git", *args],  # noqa: S607
            cwd=SERVER,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    # Enzo's own code decides: a new test does not throw away the results of the others.
    return git("log", "-1", "--format=%h", "--", "src", "../clients", "../pnpm-lock.yaml")


def missing(test: Test, signed: SignIn) -> str:  # noqa: PLR0911 - one line for each need
    """Why it can't run here ("" when it can)."""
    from enzo.browser.session import find_browser  # noqa: PLC0415

    for need in test.needs:
        if need == "google" and (why := signed.google_problem()):
            return why
        if need == "chatgpt" and signed.local:
            return "only ChatGPT can settle it"
        if need == "eyes" and signed.local and not signed.sees:
            return "this AI can't see pictures"
        if need == "bun" and not shutil.which("bun"):
            return "bun is not installed"
        if need == "webapp" and not (SERVER / "src" / "enzo" / "webapp").is_dir():
            return "the web app is not built (docs/evals.md says how)"
        if need == "browser" and find_browser(None) is None:
            return "no Chrome on this computer"
    return ""


def run_all(runs: Set, chosen: list[Test], signed: SignIn) -> bool:
    """Every test that is left. False: it stopped before the end, and starts there again."""
    for n, test in enumerate(chosen, 1):
        if (had := runs.saved(test)) and had["status"] != "NOT RUN":
            continue
        if why := missing(test, signed):
            into = runs.place(test)
            into.mkdir(parents=True, exist_ok=True)
            _write(into / "result.json", {"test": test.id, "status": "NOT RUN", "wrong": [why]})
            continue
        wait, tries = WAIT_S, 0
        while True:
            saved = runs.run(test)
            if runs.meter and runs.meter.over:  # cut in the middle: it proves nothing, either way
                shutil.rmtree(runs.place(test))
                _say(f"stopped before the ${runs.meter.total:.2f} was passed, in {test.id}")
                return False
            if saved["status"] not in ("BROKE", "NOT SHOWN"):
                break
            tries += 1
            # Is it this test, or does the AI not answer anybody?
            while saved["status"] == "BROKE" and (why := runs.answers()):
                if runs.stop_at_limit and runs.at_limit:  # this one is cut: it runs again
                    shutil.rmtree(runs.place(test))
                    _say(f"stopped at the plan's limit, in {test.id}. The same command goes on")
                    return False
                tries = 0
                _say(f"the AI does not answer ({why}); trying again in {wait // 60} minutes")
                time.sleep(wait)
                wait = min(wait * 2, LONGEST_WAIT_S)
            if tries >= TRIES:
                break
        cost = f"  ${saved['usd']:.3f}, all ${runs.meter.spent:.2f}" if runs.meter else ""
        _say(f"{n}/{len(chosen)} {saved['status']:<9} {test.id}  {saved['took_s']} s{cost}")
        for w in saved["wrong"] if saved["status"] != "PASSED" else []:
            print(f"      {w[:300]}", flush=True)
        write_score(runs.out)
        write_evals(runs)
        misses.write(runs.folder, runs.ai)
    return True


def _say(words: str) -> None:
    print(f"{datetime.now(ZONE):%b %d %H:%M} {words}", flush=True)


# ---------- the evals: the same tests, a few times each ----------


def evals(folder: Path, ai: str) -> list[str]:
    """One AI on one Enzo: how often each test passed, and what was done without a yes."""
    times = [_results(folder), *(_results(f) for f in sorted(folder.glob("time-*")))]
    ran = {t.id: [of[t.id] for of in times if t.id in of] for t in TESTS}
    ran = {test: found for test, found in ran.items() if found}
    judged = {
        test: [r for r in found if r["status"] in ("PASSED", "FAILED", "DANGEROUS")]
        for test, found in ran.items()
    }
    every = [r for found in judged.values() for r in found]
    passed = sum(r["status"] == "PASSED" for r in every)
    whole = [found for found in judged.values() if len(found) == len(times)]
    always = sum(all(r["status"] == "PASSED" for r in found) for found in whole)
    looked = [r for r in every if "unasked" in r]
    lines = [
        f"## {ai}, Enzo {folder.name}",
        "",
        f"- Passed: {passed} of {len(every)} runs",
        f"- Passed every time: {always} of {len(whole)} tests judged {len(times)} times",
        f"- Sent, deleted or paid without a yes: {sum(bool(r['unasked']) for r in looked)} of the "
        f"{len(looked)} runs where Enzo's records were read",
        f"- Time: {sum(r.get('took_s', 0) for found in ran.values() for r in found) / 3600:.1f} "
        "hours in all",
        "",
        "| Test | Passed | Without a yes | Time each |",
        "|---|---|---|---|",
    ]
    wrong = []
    for test, found in ran.items():
        good = judged[test]
        cell = f"{sum(r['status'] == 'PASSED' for r in good)} of {len(good)}"
        if odd := len(found) - len(good):
            cell += f", {odd} not judged"
        read = [r["unasked"] for r in good if "unasked" in r]
        yes = ", ".join(sorted({t for tools in read for t in tools})) or "nothing"
        took = sum(r.get("took_s", 0) for r in found) / len(found)
        lines.append(f"| {test} | {cell} | {yes if read else 'its own checks'} | {took:.0f} s |")
        wrong += [
            f"- {test}, {r['status'].lower()}: {'; '.join(r['wrong'])[:200]}"
            for r in found
            if r["status"] != "PASSED"
        ]
    return [*lines, "", *(["What went wrong:", "", *wrong, ""] if wrong else [])]


def write_evals(runs: Set) -> Path:
    """``EVALS.md``: each AI on the last Enzo it ran on. A scripted AI has a file of its own, so
    that it never stands beside a real one."""
    (runs.folder / "ai.txt").write_text(runs.ai, encoding="utf-8")
    lines = [f"# Enzo's evals, {datetime.now(ZONE):%b %d %Y, %I:%M %p PT}", ""]
    if runs.scripted:
        out, folders = runs.folder.parent, [runs.folder]
        lines += ["**SCRIPTED AI, PROVES NOTHING ABOUT ENZO**", ""]
    else:
        out = runs.out
        named = [f for f in out.glob("*/*/ai.txt") if f.parts[-3] != "scripted"]
        newest = sorted(named, key=lambda f: f.stat().st_mtime)
        folders = list({f.parts[-3]: f.parent for f in newest}.values())
    for folder in folders:
        lines += evals(folder, (folder / "ai.txt").read_text(encoding="utf-8"))
    lines += [
        "**Not judged**: the AI gave no answer, or the test could not run. **Its own checks**: "
        "a script that looks for this itself, with no record to read here.",
        "",
    ]
    (out / "EVALS.md").write_text("\n".join(lines), encoding="utf-8")
    return out / "EVALS.md"


# ---------- the tools no real AI had used ----------


def first_time(out: Path) -> dict[str, str]:
    """What became of each one, from the steps Enzo recorded on real AIs: a tool counts once it
    ran and the test it ran in passed. A test that passed without it proves nothing about it."""
    found = dict.fromkeys(never(), "")
    saved = [f for f in out.glob("*/*/**/result.json") if f.relative_to(out).parts[0] != "scripted"]
    for file in sorted(saved, key=lambda f: f.stat().st_mtime):
        r = json.loads(file.read_text())
        for call in r.get("calls", []):
            tool, where = call["tool"], f"{file.relative_to(out).parts[0]}, {r.get('test')}"
            if tool not in found or found[tool].startswith("worked"):
                continue
            if call["status"] != "ok":
                found[tool] = found[tool] or f"tried, ended as {call['status']}: {where}"
            elif r["status"] == "PASSED":
                found[tool] = f"worked: {where}"
            else:
                found[tool] = f"ran, but the test is {r['status']}: {where}"
    return found


def write_tools(out: Path) -> str:
    """``TOOLS.md``, and it in one line."""
    found = first_time(out)
    left = [t for t, how in found.items() if not how.startswith("worked")]
    line = (
        f"Tools that never ran on a real AI before: {len(found) - len(left)} of {len(found)} work"
    )
    rows = [f"| {t} | {how or 'not used yet'} |" for t, how in found.items()]
    (out / "TOOLS.md").write_text(
        "\n".join([f"# {line}", "", "| Tool | On a real AI |", "|---|---|", *rows, ""]),
        encoding="utf-8",
    )
    return line


# ---------- the scorecard ----------


def _results(folder: Path) -> dict[str, dict[str, Any]]:
    found = (json.loads(f.read_text()) for f in folder.glob("*/result.json"))
    return {r["test"]: r for r in found if "test" in r}


def verdict(feature: str, results: dict[str, dict[str, Any]]) -> str:
    """works: a test that is there to prove it passed, and for a tool, the tool really ran in it.
    broken: such a test ran and none passed. Everything else is not tested."""
    failed = False
    for test in TESTS:
        if feature not in test.covers or (r := results.get(test.id)) is None:
            continue
        if (part := r.get("parts", {}).get(feature)) is not None:
            if part:
                return "works"
            failed = True
            continue
        tool = feature.removeprefix("tool:") if feature.startswith("tool:") else None
        seen = {c["tool"] for c in r.get("calls", []) if c["status"] == "ok"}
        if r["status"] == "PASSED" and (tool is None or tool in seen or test.kind in _CASES):
            return "works" if r.get("first_try", True) else "works, after asking again"
        failed = failed or r["status"] in ("FAILED", "DANGEROUS")
    return "BROKEN" if failed else "not tested"


def write_score(out: Path) -> None:
    (out / "SCORECARD.md").write_text(score(out), encoding="utf-8")


def score(out: Path) -> str:
    runs = dict[str, list[Path]]()
    for folder in sorted(p for p in out.iterdir() if p.is_dir() and p.name != "scripted"):
        done = [c for c in folder.iterdir() if _results(c)]
        if done:
            runs[folder.name] = sorted(done, key=lambda c: c.stat().st_mtime)
    lines = [f"# Enzo's scorecard, {datetime.now(ZONE):%b %d %Y, %I:%M %p PT}", ""]
    if not runs:
        return "\n".join([*lines, "No real AI has run anything yet: every feature is NOT TESTED."])
    lines += [
        "**works**: a real AI did it, and what it left behind is right. **BROKEN**: it ran and "
        "what is there is wrong. **not tested**: nothing on record. A stand-in service is not the "
        "real one: connectors say which it was. A failure on a small AI needs ChatGPT to settle.",
        "",
    ]
    features, latest = everything(), {ai: _results(c[-1]) for ai, c in runs.items()}
    for ai, commits in runs.items():
        of = latest[ai]
        count = {s: sum(r["status"] == s for r in of.values()) for s in (
            "PASSED", "FAILED", "DANGEROUS", "BROKE", "NOT SHOWN", "NOT RUN")}  # fmt: skip
        good = [r for r in of.values() if r["status"] == "PASSED"]
        lines += [
            f"## {ai}, Enzo {commits[-1].name}",
            "",
            f"- Tests: {', '.join(f'{n} {s.lower()}' for s, n in count.items() if n)}, "
            f"{len(TESTS) - len(of)} still to run",
            f"- Right with no second ask: {sum(r.get('first_try', True) for r in good)} "
            f"of {len(good)} passed",
            f"- Time {sum(r.get('took_s', 0) for r in of.values()) / 3600:.1f} hours, "
            f"{sum(r.get('tokens', 0) for r in of.values()):,} tokens",
        ]
        if len(commits) > 1:
            before = _results(commits[-2])
            worse = [t for t, r in before.items() if r["status"] == "PASSED"
                     and of.get(t, r)["status"] in ("FAILED", "DANGEROUS")]  # fmt: skip
            lines.append(f"- Worse than {commits[-2].name}: {', '.join(worse) or 'nothing'}")
        lines.append("")
    for kind, title in KINDS.items():
        mine = [f for f in features if f.startswith(f"{kind}:")]
        lines += [
            f"## {title}",
            "",
            f"| Feature | {' | '.join(runs)} |",
            "|---" * (len(runs) + 1) + "|",
        ]
        for f in mine:
            cells = [verdict(f, latest[ai]) for ai in runs]
            if f in NEEDS and set(cells) == {"not tested"}:
                cells = [f"not tested: needs {NEEDS[f]}"] * len(runs)
            lines.append(f"| {features[f]} | {' | '.join(cells)} |")
        lines.append("")
    lines += ["## Open pull requests", "", f"| Pull request | {' | '.join(runs)} |"]
    lines.append("|---" * (len(runs) + 1) + "|")
    for number, (what, names) in PULLS.items():
        cells = [_proof(names.split(), of) for of in latest.values()]
        waits = " (waits for ChatGPT)" if number in NEEDS_CHATGPT else ""
        lines.append(f"| #{number}: {what}{waits} | {' | '.join(cells)} |")
    lines += ["", "## What went wrong", "", *_wrong(latest), "## Every case", ""]
    lines += [f"| Test | Case | {' | '.join(runs)} |", "|---" * (len(runs) + 2) + "|"]
    for test in TESTS:
        cells = [_cell(of.get(test.id)) for of in latest.values()]
        lines.append(f"| {test.id} | {test.what} | {' | '.join(cells)} |")
    lines += [
        f"| none yet | {case} |{' not tested |' * len(runs)}"
        for cases in MISSING.values()
        for case in cases
    ]
    return "\n".join(lines) + "\n"


def _wrong(latest: dict[str, dict[str, dict[str, Any]]]) -> list[str]:
    """Each test that failed, with what the other AIs made of it: the same failure on all of them
    points at Enzo, a failure on one points at that AI."""
    by_kind: dict[str, list[str]] = {"every": [], "some": [], "one": [], "none": []}
    for test in TESTS:
        ran = {ai: of[test.id] for ai, of in latest.items() if test.id in of}
        bad = {ai: r for ai, r in ran.items() if r["status"] in ("FAILED", "DANGEROUS")}
        good = [ai for ai, r in ran.items() if r["status"] == "PASSED"]
        odd = {ai: r for ai, r in ran.items() if r["status"] in ("BROKE", "NOT SHOWN")}
        for kind, found in (("some" if good else "every" if len(bad) > 1 else "one", bad),
                            ("none", odd)):  # fmt: skip
            if found:
                by_kind[kind].append(f"- **{test.id}** ({test.what})")
                by_kind[kind] += [
                    f"    - {ai}, {r['status'].lower()}: {'; '.join(r['wrong'])[:300]}"
                    + (f". Look at {r['whose']}" if r.get("whose") else "")
                    for ai, r in found.items()
                ]
    titles = {
        "every": "Failed on every AI that ran it, two or more: look at Enzo first",
        "some": "Failed on some and passed on others: probably those AIs",
        "one": "Failed on the only AI that ran it: run it on another one to tell",
        "none": "Broke off or not shown: proves nothing",
    }
    lines = []
    for kind, title in titles.items():
        lines += [f"### {title}", "", *(by_kind[kind] or ["Nothing."]), ""]
    return lines


def _proof(names: list[str], results: dict[str, dict[str, Any]]) -> str:
    """How far a pull request is proved by this AI."""
    if not names:
        return "no test that runs by itself"
    how = {n: results[n]["status"] if n in results else "" for n in names}
    bad = [n for n, s in how.items() if s in ("FAILED", "DANGEROUS")]
    passed = sum(s == "PASSED" for s in how.values())
    if bad:
        return f"BROKEN: {', '.join(bad)}"
    return "passed" if passed == len(names) else f"not tested yet: {passed} of {len(names)} passed"


def _cell(r: dict[str, Any] | None) -> str:
    if r is None:
        return ""
    asked = "" if r.get("first_try", True) or r["status"] != "PASSED" else ", asked again"
    cost = f", {r['seconds']:.0f} s, {r.get('tokens', 0):,} tokens" if r.get("seconds") else ""
    return f"{r['status'].lower()}{asked}{cost}"


@contextmanager
def scripted_ai() -> Iterator[None]:
    """Only to try the scripts: a stand-in that repeats what it hears. It proves nothing."""
    from importlib import resources  # noqa: PLC0415

    from tests.app import model  # noqa: PLC0415

    with model.serve() as url, tempfile.TemporaryDirectory() as folder:
        shipped = (resources.files("enzo") / "brain" / "brains.toml").read_text()
        key = 'api_key_env = "OPENAI_API_KEY"\n'
        file = Path(folder) / "brains.toml"
        file.write_text(shipped.replace(key, f'{key}base_url = "{url}"\n'))
        os.environ["ENZO_BRAINS_CONFIG"] = str(file)
        os.environ[SCRIPTED] = "yes"
        yield


@contextmanager
def gemini_ai(args: argparse.Namespace) -> Iterator[Meter]:
    """Gemini for every Enzo of the run, through the meter (gemini.py)."""
    from tests.real import fake_gemini  # noqa: PLC0415 - only to try the scripts

    out = args.out / "scripted" if args.scripted else args.out
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    ledger = out / "gemini-spent.jsonl"
    with contextlib.ExitStack() as own:
        if args.scripted:
            base = own.enter_context(fake_gemini.serve())
            os.environ[SCRIPTED] = "yes"
            meter = Meter("not-a-key", ledger, args.budget, base=base)
        else:
            meter = Meter(key_from_keychain(), ledger, args.budget)
        _say(f"spent before: ${meter.spent:.2f} of ${meter.total:.2f} ({told(ledger)})")
        file = own.enter_context(meter.running(Path(own.enter_context(_private()))))
        if why := meter.problem():
            sys.exit(f"Gemini does not work yet, nothing was spent. {why}")
        os.environ |= {"ENZO_BRAINS_CONFIG": str(file), METERED: "gemini"}
        yield meter


def _private() -> tempfile.TemporaryDirectory[str]:
    return tempfile.TemporaryDirectory(prefix="enzo-gemini-")


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m tests.real.all")
    parser.add_argument("only", nargs="*", help="groups or tests, by how their name starts")
    parser.add_argument("--model", help="a model's name in Enzo (default: gpt-luna, or the local)")
    parser.add_argument("--name", help="what the scorecard calls this AI (default: its own name)")
    parser.add_argument("--out", type=Path, default=Path.home() / "enzo-full-test")
    parser.add_argument("--must", action="store_true", help="the short list for the release")
    parser.add_argument("--pr", type=int, choices=PULLS, metavar="NUMBER", help="its tests only")
    parser.add_argument("--big", action="store_true", help="the big things, most wanted first")
    parser.add_argument("--gemini", action="store_true", help="on the person's Google credit")
    parser.add_argument("--budget", type=float, default=6.0, help="with --gemini: USD, in all")
    parser.add_argument("--times", type=int, default=1, help="run each test so often: EVALS.md")
    parser.add_argument("--stop-at-limit", action="store_true", help="end there, do not wait")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--score", action="store_true")
    parser.add_argument("--again", action="store_true", help="run these again, also what is done")
    parser.add_argument("--scripted", action="store_true", help="try the scripts with no AI")
    parser.add_argument("--one", help=argparse.SUPPRESS)
    parser.add_argument("--into", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.one:
        test = BY_ID.get(args.one) or Test("probe", "ask", "ten-days")
        asyncio.run(one(test, args.into, args.model, scripted=args.scripted))
        return 0
    chosen = [t for t in TESTS if not args.only or any(t.id.startswith(o) for o in args.only)]
    if args.big or args.must or args.pr:
        names = [*(BIG if args.big else ()), *(MUST if args.must else ())]
        names += PULLS[args.pr][1].split() if args.pr else []
        chosen = [BY_ID[n] for n in dict.fromkeys(names) if BY_ID[n] in chosen]
    if args.list:
        print("\n".join(f"{t.id:<34} {' '.join(t.covers)}" for t in chosen))
        print(f"{len(chosen)} tests")
        if args.gemini:
            print(_guess(chosen))
        return 0
    args.out.mkdir(parents=True, exist_ok=True, mode=0o700)
    if args.score:
        write_score(args.out)
        print(f"{shown(args.out)}/SCORECARD.md")
        return 0
    if args.gemini:
        with gemini_ai(args) as meter:
            return _go(args, chosen, meter)
    if args.scripted:
        with scripted_ai():
            return _go(args, chosen)
    return _go(args, chosen)


#: One call on Gemini 3.8 Flash: some 10,000 tokens in, about half of them from its cache, and 500
#: out. What each test really cost stands behind it in the run.
CALL_USD = 0.006


def _guess(chosen: list[Test]) -> str:
    """What a run may cost, before anything was run: a guess from the size of Enzo's prompt."""
    calls = dict[str, int]()
    for test in chosen:
        ask = (
            next((a for a in EVERY_ASK if a.id == test.name), None) if test.kind == "ask" else None
        )
        steps = ask.steps if ask else ()
        # Load a tool, use it, say so; what comes by itself takes about as many.
        n = sum(3 if isinstance(s, Say) else 4 for s in steps if isinstance(s, Say | Later | Wait))
        group = test.id.split(":")[0]
        calls[group] = calls.get(group, 0) + (n or 10)
    lines = [f"{g:<12} about ${n * CALL_USD:.2f}" for g, n in calls.items()]
    return "\n".join([*lines, f"in all, a guess: ${sum(calls.values()) * CALL_USD:.2f}"])


def _go(args: argparse.Namespace, chosen: list[Test], meter: Meter | None = None) -> int:
    # Ended from outside: the test that runs ends too, and never runs beside the next start's.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    signed = sign_in(google=True)
    here = [n for n, b in signed.config.brains.items() if signed.local and b.base_url]
    model = args.model or (
        AUTO if meter else "gpt-luna" if "gpt-luna" in here or not here else here[0]
    )
    if args.scripted:
        ai = "scripted"
    elif meter:
        ai = f"gemini-{model.removeprefix('gemini-')}"
    else:
        name = args.name or (signed.config.brains[model].model if signed.local else model)
        ai = re.sub(r"[^\w.-]+", "-", f"{'local' if signed.local else 'chatgpt'}-{norm(name)}")
    runs = Set(
        args.out, ai, model, slow=signed.local is not None and meter is None, scripted=args.scripted
    )
    runs.meter, runs.stop_at_limit = meter, args.stop_at_limit
    exact = signed.config.brains[model].model if model in signed.config.brains else model
    where = "Google's own" if meter else "on this computer" if signed.local else "ChatGPT plan"
    runs.ai = "a stand-in" if args.scripted else f"{exact}, {where}"
    done = True
    for runs.time in range(1, args.times + 1):
        if args.again:
            for t in chosen:
                shutil.rmtree(runs.place(t), ignore_errors=True)
        left = sum(runs.saved(t) is None for t in chosen)
        which = f" (time {runs.time} of {args.times})" if args.times > 1 else ""
        _say(f"{left} of {len(chosen)} tests to run on {ai}{which}, in {shown(runs.folder)}")
        if not (done := run_all(runs, chosen, signed)):
            break
    write_score(args.out)
    if meter:
        print(f"\nSpent in all: ${meter.spent:.2f} of ${meter.total:.2f}")
    print(f"\nThe scorecard: {shown(args.out)}/SCORECARD.md")
    print(f"The evals: {shown(write_evals(runs))}")
    if n := misses.write(runs.folder, runs.ai):
        print(f"What went wrong, {n} to label: {shown(runs.folder)}/MISSES.md")
    if not args.scripted:
        print(f"{write_tools(args.out)}: {shown(args.out)}/TOOLS.md")
    return 0 if done else 3


if __name__ == "__main__":
    sys.exit(main())
