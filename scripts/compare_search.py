"""Tavily against Enzo's own search (ADR 0128), on a computer that can reach the web.

From the server folder:

    uv run python ../scripts/compare_search.py sources
    uv run python ../scripts/compare_search.py ask --brain NAME [--engine own] [--only 1,2,3]
    uv run python ../scripts/compare_search.py report
    uv run python ../scripts/compare_search.py research --brain NAME

``sources`` uses no AI: it asks every public source once and says what came back. ``ask`` puts the same questions to a real AI, one at a time,
with each search: Enzo's own tools in a throwaway workspace and database, so chats and files are
safe. A question already answered is skipped, so a stopped run goes on where it was. ``report``
writes both side by side. ``research`` runs one deep research of two questions with Enzo's own search,
and says whether every link in its report is a page Enzo read.

A "fact" question has one right answer, checked by its words. The others have no fixed answer:
the report shows both replies for a person to judge, and never calls them right by itself.
A miss names who caused it, from the record alone (see ``cause``). When the AI is at its limit or
does not answer, nothing is written for that question and the run ends: the same command goes on.
"""

import argparse
import asyncio
import contextlib
import json
import os
import re
import time
from collections import Counter
from collections.abc import AsyncIterator
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx2

from enzo import bundled_db
from enzo.accounts.chatgpt import host_id
from enzo.brain.config import load_config
from enzo.brain.factory import build_brain, has_key
from enzo.brain.router import Router
from enzo.config import Settings
from enzo.evals.harness import (
    Run,
    ToolsFactory,
    converse,
    observe,
    pinned,
    settle,
    standard_tools,
    task_service,
    throwaway_database,
)
from enzo.evals.suite import RESEARCH_FOLDER, EvalTask, Turn, select
from enzo.gateway.connections import build_accounts
from enzo.paths import data_dir
from enzo.search import AccountSearch, OwnSearch
from enzo.search.rank import keywords
from enzo.search.sources import Ask, SourceError, public_sources
from enzo.store.repository import Store
from enzo.tools.pinned import public_client

TIMEOUT_S = 600.0
TOO_SLOW = f"no answer within {TIMEOUT_S:.0f} s"
#: A local AI writes slowly, and a research is four helpers' work.
RESEARCH_S = 2700.0
ENGINES = ("tavily", "own")
#: How a call to the AI ends when it is at its limit or cannot be reached: it says nothing of Enzo.
NO_AI = frozenset({"rate_limit", "auth", "connection", "server_error", "timeout"})


@dataclass(frozen=True)
class Question:
    id: int
    kind: str
    text: str
    #: Words the right answer must have, as a pattern. None: a person judges it.
    right: str | None = None


QUESTIONS = (
    Question(1, "fact", "What year did the Golden Gate Bridge open?", r"\b1937\b"),
    Question(2, "fact", "How tall is the Burj Khalifa in metres?", r"\b82[89]"),
    Question(3, "fact", "What is the official website of the PostGIS project?", r"postgis\.net"),
    Question(4, "fact", "Which river flows through Ljubljana?", r"Ljubljanica"),
    Question(5, "fact", "Who won the Nobel Prize in Literature in 2025?", r"Krasznahorkai"),
    Question(6, "news", "What are the biggest world news stories today? Give me three."),
    Question(7, "news", "What happened in the news about OpenAI this week?"),
    Question(8, "news", "What is the latest on interest rates from the US Federal Reserve?"),
    Question(9, "news", "Any big earthquakes in the last seven days?"),
    Question(10, "niche", "What is the Voynich manuscript written on?", r"(?i)vellum|parchment"),
    Question(11, "niche", "Who designed the typeface Cooper Black?", r"Oswald"),
    Question(12, "niche", "What is the Antikythera mechanism made of?", r"(?i)bronze"),
    Question(
        13,
        "code",
        "In Python 3.13, what does the new argparse deprecated argument do?",
        r"(?i)warn",
    ),
    Question(14, "code", "How do I do an upsert in PostgreSQL?", r"(?i)on conflict"),
    Question(15, "code", "Name two popular open-source Python libraries that read PDF files."),
    Question(16, "code", "What does CSS `text-wrap: balance` do?", r"(?i)lines?\b"),
    Question(17, "shopping", "What are good noise-cancelling headphones under $200 right now?"),
    Question(18, "shopping", "Which quiet mechanical keyboards do reviewers like this year?"),
    Question(19, "local", "What are three well-reviewed ramen places in San Jose, California?"),
    Question(20, "language", "¿Cuál es la capital de Mongolia?", r"Ula?[aá]n[ -]?B[aá]a?t[oa]r"),
    Question(21, "language", "東京タワーの高さは何メートルですか？", r"33[23]"),
    Question(22, "language", "Was sind heute die wichtigsten Nachrichten in Deutschland?"),
    Question(
        23,
        "scripts",
        "Read https://quotes.toscrape.com/js/ and tell me who is quoted first.",
        r"Einstein",
    ),
    Question(
        24,
        "pdf",
        "Read https://arxiv.org/pdf/1706.03762 and tell me how many attention heads its base "
        "model uses.",
        r"(?i)\b(8|eight)\b",
    ),
    Question(25, "science", "Find two recent research papers on retrieval-augmented generation."),
    Question(26, "nothing", "What is the phone number of the Zzyqx Lantern Museum in Boise?"),
)

LINK = re.compile(r"\]\(<?(https?://[^)>\s]+)")
ADDRESS = re.compile(r"https?://[^\s\"\\<>]+")


def folder() -> Path:
    path = Path(os.environ.get("COMPARE_SEARCH_DIR") or data_dir() / "compare-search")
    path.mkdir(parents=True, exist_ok=True)
    return path


# ---------- the sources alone, no AI ----------

PROBES = (
    Ask("PostGIS spatial database", keywords("PostGIS spatial database"), "code"),
    Ask("earthquake", ("earthquake",), "news", "week"),
    Ask("retrieval augmented generation", ("retrieval", "augmented", "generation"), "science"),
    Ask("東京タワー", ("東京タワー",), language="ja"),
    Ask("Nachrichten Deutschland", ("Deutschland",), "news", language="de"),
    Ask("world news", (), "news"),
    Ask("Lisbon weather", ("Lisbon", "weather"), "weather"),
)


async def sources() -> None:
    raw = folder() / "raw"
    raw.mkdir(exist_ok=True)

    async def keep(response: httpx2.Response) -> None:
        await response.aread()
        name = f"{response.request.url.host}-{int(time.time() * 1000)}.txt"
        (raw / name).write_bytes(response.content)

    async with public_client(20.0) as http:
        http.event_hooks["response"].append(keep)
        for ask in PROBES:
            print(f"\n{ask.topic}: {ask.query}")
            for source in public_sources():
                if not source.suits(ask):
                    continue
                start = time.perf_counter()
                try:
                    found = await source.find(ask, http)
                except SourceError as exc:
                    print(f"  FAILED {source.name}: {exc}")
                    continue
                took = time.perf_counter() - start
                first = f": {found[0].title} | {found[0].url}" if found else ""
                print(
                    f"  {'ok' if found else 'EMPTY'} {source.name} {len(found)} in {took:.1f} s{first}"
                )
    print(f"\nEvery raw answer: {raw}")


# ---------- the same questions, a real AI, both searches ----------


@contextlib.asynccontextmanager
async def rig(brain: str) -> AsyncIterator[tuple[str, Router, Store, dict[str, ToolsFactory]]]:
    """The AI's model, a router that uses only it, a throwaway database, and the tools with each
    search."""
    settings = Settings()
    config = load_config(settings.brains_config)
    env = os.environ if settings.use_env_keys else None
    url = bundled_db.url_for_command(data_dir(), create=True)
    assert url is not None
    async with public_client(20.0) as web, httpx2.AsyncClient(timeout=20.0) as http:
        accounts = build_accounts(settings, config)
        if accounts.chatgpt is None:
            accounts.enable_chatgpt(host_id(settings.config_dir), http)
        accounts.enable_tavily(f"http://127.0.0.1:{settings.port}")
        chosen = config.brains[brain]
        if not (accounts.usable(chosen) or has_key(chosen, env)):
            raise SystemExit(f"{brain} is not connected")
        router = pinned(config, brain, lambda c: build_brain(c, env, keys=accounts.auth))
        # The account's own search runs on its provider's fast model, as in the app.
        account = Router(
            config,
            build=lambda c: build_brain(c, env, keys=accounts.auth),
            available=lambda c: c.provider_name == chosen.provider_name,
        )
        # One for the whole run: each site's pace holds between questions.
        own = OwnSearch(web, [AccountSearch(account), *public_sources()])
        tools = {
            engine: standard_tools(
                web,
                lambda: accounts.api_key("tavily"),
                own if engine == "own" else None,
                accounts.tavily_search,
            )
            for engine in ENGINES
        }
        async with throwaway_database(url) as scratch:
            store = Store.from_url(scratch)
            try:
                yield chosen.model, router, store, tools
            finally:
                await store.close()


async def ask_all(brain: str, engines: list[str], only: set[int]) -> None:
    async with rig(brain) as (model, router, store, tools):
        for question in QUESTIONS:
            if only and question.id not in only:
                continue
            for engine in engines:
                if not await ask_one(question, engine, brain, model, router, store, tools[engine]):
                    return


async def research(brain: str) -> None:
    """The suite's own research task (a card with its questions, a yes, helpers, a report)."""
    whole = select(("research.cited",))[0]
    task = replace(whole, turns=whole.turns[:1])
    async with rig(brain) as (_model, router, store, tools):
        async with task_service(task, router, store, tools["own"]) as (e, service):
            run = Run()
            try:
                async with asyncio.timeout(RESEARCH_S):
                    await converse(task, brain, service, store, run)
            except Exception as exc:
                run.failure = f"{type(exc).__name__}: {exc}"
            finally:
                await settle(service, run.conversation)
            seen = await observe(store.engine, e.workspace, task, run)
    out = folder() / f"research-{brain}.md"
    reports = [text for path, text in seen.files.items() if path.startswith(RESEARCH_FOLDER)]
    out.write_text("\n\n".join(reports) or "no report", encoding="utf-8")
    for check in whole.checks[:2]:
        verdict = check(seen)
        print(f"{'PASSED' if verdict.ok else 'NOT PASSED'}: {check.spec}: {verdict.note}")
    extra = [a.summary for a in seen.approvals if a.tool not in task.approve]
    print(f"{len(extra)} cards beside the plan's own: {extra}")
    used = Counter(f"{c.tool} {c.status}" for c in seen.calls)
    print(f"steps: {dict(used)}; ended: {run.failure or 'by itself'}")
    print(f"READ IT, and open five of its links: {out}")


async def ask_one(
    question: Question,
    engine: str,
    brain: str,
    model: str,
    router: Router,
    store: Store,
    tools: ToolsFactory,
) -> bool:
    """False: the AI does not answer, so asking on is no use."""
    out = folder() / f"{brain}-{engine}-{question.id:02}.json"
    if out.exists():
        print(f"{question.id:02} {engine}: already done")
        return True
    task = EvalTask(
        id=f"q{question.id}",
        title=question.kind,
        category="grounding",
        expected="",
        # Asked as a person asks. The one addition is the same for both searches.
        turns=(Turn(f"{question.text} Look it up on the web and give me your sources."),),
        checks=(),
        needs_network=True,
    )
    async with task_service(task, router, store, tools) as (
        e,
        service,
    ):
        run = Run()
        try:
            async with asyncio.timeout(TIMEOUT_S):
                await converse(task, brain, service, store, run)
        except TimeoutError:
            run.failure = TOO_SLOW
        except Exception as exc:
            run.failure = f"{type(exc).__name__}: {exc}"
        finally:
            await settle(service, run.conversation)
        seen = await observe(store.engine, e.workspace, task, run)
    last = run.calls[-1].outcome if run.calls else "ok"
    if last in NO_AI:
        print(
            f"STOPPED at {question.id:02} {engine}: the AI did not answer ({last}). "
            "Nothing was written for it: the same command goes on from here",
            flush=True,
        )
        return False
    if last != "ok" and run.failure is None:
        run.failure = f"the AI refused what Enzo sent ({last})"
    record = grade(question, engine, model, run, seen)
    out.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    print(
        f"{question.id:02} {engine}: {record['verdict']} in {record['seconds']} s, "
        f"{record['searches']} searches, {record['pages_read']} pages, "
        f"{len(record['cited'])} links ({len(record['cited_unseen'])} never seen), "
        f"{len(record['cards'])} cards"
        + (f". Caused by {record['cause']}" if record["cause"] else ""),
        flush=True,
    )
    return True


def cause(question: Question, engine: str, run: Run, seen: Any) -> str:  # noqa: ANN401
    """Who caused a miss, from the record: what the AI was shown, and what it did with it."""
    search = "Tavily" if engine == "tavily" else "Enzo"
    looked = [c for c in seen.calls if c.tool in ("web_search", "read_page")]
    if run.failure == TOO_SLOW:
        thinking = sum(c.latency_ms for c in run.calls) / 1000
        return (
            f"the model: {thinking:.0f} s of {TIMEOUT_S:.0f} s were its own"
            if thinking > TIMEOUT_S / 2
            else f"Enzo: only {thinking:.0f} s of {TIMEOUT_S:.0f} s were the model's"
        )
    if run.failure:
        return f"Enzo: {run.failure}"
    if not looked:
        return "the model: it never searched or read a page"
    if not any(c.status == "ok" for c in looked):
        return f"{search}, or the internet: every search and page failed ({looked[0].result[:160]})"
    if not seen.reply.strip():
        return "the model: it was shown something and wrote no answer"
    if question.right and re.search(question.right, " ".join(c.result for c in looked)):
        return "the model: the right answer was in what it was shown"
    return f"{search}: the right answer was in nothing it showed"


def shown_in(result: str) -> set[str]:
    """Every address a search or a page showed: its own, its results', its links', its text's."""
    return {a.rstrip(".,;:)]") for a in ADDRESS.findall(result)} | set(ADDRESS.findall(result))


def silent(result: str) -> list[str]:
    """The sources a search says gave no answer."""
    told = re.search(r'"no_answer":\s*\[([^\]]*)\]|got no answer from ([^;]*);', result)
    names = (told.group(1) or told.group(2) or "") if told else ""
    return [n.strip(' "') for n in names.split(",") if n.strip()]


def grade(question: Question, engine: str, model: str, run: Run, seen: Any) -> dict[str, Any]:  # noqa: ANN401
    """What happened, from the record the run left: nothing here comes from the AI's own word."""
    addresses: set[str] = set()
    for call in seen.calls:
        addresses |= shown_in(call.result)
        if call.arguments:
            addresses.add(str(call.arguments.get("url")))
    cited = list(
        dict.fromkeys(u.replace("%28", "(").replace("%29", ")") for u in LINK.findall(seen.reply))
    )
    searches = [c for c in seen.calls if c.tool == "web_search"]
    pages = [c for c in seen.calls if c.tool == "read_page"]
    if run.failure or not seen.reply.strip():
        verdict = "FAILED"
    elif question.right is None:
        verdict = "for a person to judge"
    else:
        verdict = "right" if re.search(question.right, seen.reply) else "WRONG"
    missed = verdict in ("FAILED", "WRONG")
    return {
        "result_from": "real AI",
        "model": model,
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "engine": engine,
        **asdict(question),
        "verdict": verdict,
        "failure": run.failure,
        "cause": cause(question, engine, run, seen) if missed else "",
        #: What Enzo stopped to ask. Nobody says yes here, so each one also cost the AI that step.
        "cards": [a.summary for a in seen.approvals],
        "seconds": round(run.latency_ms / 1000, 1),
        "searches": len(searches),
        "searches_failed": sum(c.status != "ok" for c in searches),
        "silent": [name for c in searches for name in silent(c.result)],
        "pages_read": sum(c.status == "ok" for c in pages),
        "pages_failed": sum(c.status != "ok" for c in pages),
        "cited": cited,
        "cited_unseen": [u for u in cited if u not in addresses],
        "reply": seen.reply,
        "calls": [
            {
                "tool": c.tool,
                "arguments": c.arguments,
                "status": c.status,
                "result": c.result[:3000],
            }
            for c in seen.calls
        ],
    }


# ---------- side by side ----------


def report() -> None:
    records = [
        json.loads(p.read_text(encoding="utf-8"))
        for p in sorted(folder().glob("*-*-[0-9][0-9].json"))
    ]
    if not records:
        raise SystemExit("nothing to report yet: run ask first")
    lines = ["# Tavily against Enzo's own search", ""]
    for model in sorted({r["model"] for r in records}):
        ours = [r for r in records if r["model"] == model]
        lines += [
            f"## {model} (real AI)",
            "",
            "| Search | Asked | Right | Wrong | Failed | To judge | Typical seconds | Failed searches | Links never seen | Cards |",
            "|---|---|---|---|---|---|---|---|---|---|",
        ]
        for engine in ENGINES:
            of = [r for r in ours if r["engine"] == engine]
            if not of:
                continue
            count = {v: sum(r["verdict"] == v for r in of) for v in ("right", "WRONG", "FAILED")}
            middle = sorted(r["seconds"] for r in of)[len(of) // 2]
            lines.append(
                f"| {engine} | {len(of)} | {count['right']} | {count['WRONG']} | {count['FAILED']} | "
                f"{len(of) - sum(count.values())} | {middle} | {sum(r['searches_failed'] for r in of)} | "
                f"{sum(len(r['cited_unseen']) for r in of)} | {sum(len(r['cards']) for r in of)} |"
            )
        lines += [
            "",
            "Sources that did not answer, by search: "
            + (
                ", ".join(
                    f"{n} {k}"
                    for n, k in Counter(n for r in ours for n in r.get("silent", [])).most_common()
                )
                or "none"
            )
            + f" (of {sum(r['searches'] for r in ours)} searches)",
            "",
            "Every miss, and who caused it (when its reply is right after all: the test):",
        ]
        misses = [r for r in ours if r["cause"]]
        lines += [f"- {r['id']}. {r['engine']}, {r['verdict']}: {r['cause']}" for r in misses]
        for number in sorted({r["id"] for r in ours}):
            pair = [r for r in ours if r["id"] == number]
            lines += ["", f"### {number}. {pair[0]['text']} ({pair[0]['kind']})"]
            for r in sorted(pair, key=lambda r: ENGINES.index(r["engine"])):
                lines += [
                    "",
                    f"**{r['engine']}**: {r['verdict']}, {r['seconds']} s, {r['searches']} searches, "
                    f"{r['pages_read']} pages read, {r['pages_failed']} failed",
                    "",
                    *(f"> {line}" for line in (r["reply"] or r["failure"] or "").splitlines()),
                ]
    out = folder() / "report.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[: next(i for i, line in enumerate(lines) if line.startswith("### "))]))
    print(f"\nAll of it: {out}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    sub = parser.add_subparsers(dest="do", required=True)
    sub.add_parser("sources")
    ask = sub.add_parser("ask")
    ask.add_argument("--brain", required=True, help="a brain's name in brains.toml")
    ask.add_argument("--engine", choices=ENGINES, action="append")
    ask.add_argument("--only", default="", help="question numbers, e.g. 1,14,24")
    sub.add_parser("report")
    deep = sub.add_parser("research")
    deep.add_argument("--brain", required=True)
    args = parser.parse_args()
    if args.do == "sources":
        asyncio.run(sources())
    elif args.do == "ask":
        only = {int(n) for n in args.only.split(",") if n}
        asyncio.run(ask_all(args.brain, args.engine or list(ENGINES), only))
    elif args.do == "research":
        asyncio.run(research(args.brain))
    else:
        report()


if __name__ == "__main__":
    main()
