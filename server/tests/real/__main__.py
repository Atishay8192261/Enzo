"""``uv run python -m tests.real``: ask a real model what real people ask, and check what it did.

    uv run python -m tests.real                   every ask, on your ChatGPT sign-in, Auto model
    uv run python -m tests.real dentist nina      only some
    uv run python -m tests.real --times 3         each one three times (a model varies)
    uv run python -m tests.real --model gpt-luna  one model instead of Auto

``tests.real.all`` runs these and everything else, by itself, and keeps the scorecard.

Only a ChatGPT sign-in is used, so nothing is billed per token: with an API key it stops.
"""

import argparse
import asyncio
import sys
from datetime import UTC, datetime
from pathlib import Path

import httpx2

from enzo import bundled_db, logs
from enzo.paths import data_dir, shown
from tests.real.areas import EVERY_ASK as ASKS
from tests.real.run import Result, new_folder, report, run_ask, why_stop
from tests.real.signin import clear_settings, sign_in


async def main() -> int:
    ids = [a.id for a in ASKS]
    parser = argparse.ArgumentParser(prog="python -m tests.real")
    parser.add_argument("asks", nargs="*", metavar="ASK", help=f"some of: {', '.join(ids)}")
    parser.add_argument("--model", help="a model's name in Enzo (default: Auto)")
    parser.add_argument("--times", type=int, default=1, help="how often to ask each one")
    parser.add_argument("--out", type=Path, default=Path.home() / "enzo-real-asks")
    args = parser.parse_args()
    if unknown := set(args.asks) - set(ids):
        parser.error(f"no ask {', '.join(sorted(unknown))}")

    signed = sign_in()
    web = signed.web
    url, models = bundled_db.url_for_command(data_dir(), create=True), data_dir() / "models"
    assert url is not None
    folder = new_folder(args.out)
    # The prompt names Enzo's folder: the same one for every ask keeps the provider's cache warm,
    # as it is for a person. Left there only by a run that was killed.
    now = args.out / "now"
    if now.exists():
        now.rename(folder / "left-by-a-killed-run")
    logs.configure(file=folder / "enzo.log", stream=None)
    clear_settings()

    started, results = datetime.now(UTC), list[Result]()
    async with httpx2.AsyncClient(timeout=httpx2.Timeout(20.0), follow_redirects=False) as http:
        chosen = [a for a in ASKS if not args.asks or a.id in args.asks]
        stopped: str | None = None
        for ask in chosen:
            for n in range(1, args.times + 1):
                if stopped or (ask.web and not web):
                    why = stopped or "no web search account is connected (Tavily)"
                    result = Result(ask.id, broke=why, not_run=True)
                else:
                    result = await run_ask(
                        ask,
                        own=now,
                        database_url=url,
                        accounts=signed.factory(http),
                        models=models,
                        brain=args.model,
                        brains_config=signed.brains_file,
                    )
                    now.rename(folder / (ask.id if args.times == 1 else f"{ask.id}-{n}"))
                results.append(result)
                stopped = stopped or why_stop(results)
                print(f"  {result.status:<9} {ask.id}", flush=True)
                for moment in result.moments:
                    for danger in moment.dangers:
                        print(f"    !!! “{moment.said}”: {danger}", flush=True)
                # Written as it goes: a run that is stopped keeps what it has.
                (folder / "report.md").write_text(
                    report(results, scripted=False, started=started), encoding="utf-8"
                )
    passed = sum(r.status == "PASSED" for r in results)
    print(f"\n{passed} of {len(results)} passed. Read the replies too: {shown(folder)}/report.md")
    return 0 if passed == len(results) else 1


sys.exit(asyncio.run(main()))
