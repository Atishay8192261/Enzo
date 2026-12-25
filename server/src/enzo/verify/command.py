"""`enzo verify`: run each check of spec §17 end to end and write the evidence.

    enzo verify                    each connected account's everyday model
    enzo verify --brain all        every connected model (repeat --brain NAME for some)
    enzo verify --check memory     only some checks (repeatable)
    enzo verify --offline          a scripted brain plays the model: checks Enzo's own machinery,
                                   no account, no network (CI runs it)

Everything runs in a throwaway database and workspace (the user's chats, memory, files and
schedule are never touched). Verify's own checks reach no one: the web and the email outbox are
fakes in this process. The eval check runs the eval suite as `enzo eval` does (public web lookups).
The report goes to ``<data>/verify/<run>/report.md`` and ``report.json``; the exit code is 1
when any check failed.
"""

import asyncio
import contextvars
import os
import time
from collections.abc import Callable, Coroutine, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx2

from enzo import __version__, bundled_db, logs
from enzo.accounts.chatgpt import host_id
from enzo.brain.config import BrainConfig, BrainsConfig, load_config
from enzo.brain.factory import build_brain, has_key
from enzo.brain.provider import BrainProvider
from enzo.brain.router import BrainFactory
from enzo.config import Settings
from enzo.evals.command import choose, reachable
from enzo.evals.harness import ToolsFactory, standard_tools, throwaway_database
from enzo.evals.scripted import offline_http, tools_for
from enzo.gateway.connections import build_accounts
from enzo.paths import data_dir, private_dir, shown
from enzo.redact import redact
from enzo.search import OwnSearch
from enzo.store.repository import Store
from enzo.verify import tasks
from enzo.verify.checks import CHECKS, Check, chosen
from enzo.verify.report import MARK, BrainInfo, CheckRun, VerifyReport, markdown, save
from enzo.verify.rig import Ctx, Finding
from enzo.verify.scripted import agent

OK, BAD, NOTE = "✓", "✗", "·"
SCRIPTED = ("scripted-a", "scripted-b")


def results_dir() -> Path:
    return data_dir() / "verify"


def scripted_config() -> BrainsConfig:
    """Two scripted brains of two "providers", with Enzo's default routing and context."""
    brain = {
        "api": "openai-responses",
        "api_key_env": "ENZO_SCRIPTED",
        "tier": "balanced",
        "recommended": True,
        "pricing": {"source": "scripted: no model, no cost", "rates": {"input": 0, "output": 0}},
    }
    brains = {name: {**brain, "provider": name, "model": f"{name}-1"} for name in SCRIPTED}
    return BrainsConfig.model_validate({"brains": brains})


def scripted_build(c: BrainConfig) -> BrainProvider:
    return agent(model=c.model, provider=c.provider_name)


def main(*, brains: Sequence[str], checks: Sequence[str], offline: bool) -> int:
    try:
        wanted = chosen(checks)
    except KeyError as exc:
        print(f"{BAD} {exc.args[0]}")
        return 1
    folder = private_dir(results_dir() / new_run_id(results_dir()))
    logs.configure(file=folder / "verify.log", stream=None)
    url = bundled_db.url_for_command(data_dir(), create=True)
    assert url is not None  # noqa: S101 - create=True always gives one
    return asyncio.run(_main(brains, wanted, url, folder, offline=offline))


async def _main(
    wanted: Sequence[str], checks: Sequence[Check], url: str, folder: Path, *, offline: bool
) -> int:
    settings = Settings()
    config = load_config(settings.brains_config)
    async with httpx2.AsyncClient(timeout=httpx2.Timeout(20.0), follow_redirects=False) as http:
        if offline:
            config = scripted_config()
            build: BrainFactory = scripted_build
            secrets: list[str] = []
            eval_tools: ToolsFactory = tools_for(offline_http())
            online = True  # the scripted run's web is a fake that always answers
            names = list(wanted) if wanted and "all" not in wanted else list(SCRIPTED)
            unknown = [n for n in names if n not in SCRIPTED]
            if unknown:
                print(
                    f"{BAD} Offline, the brains are {', '.join(SCRIPTED)}, not {', '.join(unknown)}"
                )
                return 1
        else:
            accounts = build_accounts(settings, config)
            if accounts.chatgpt is None:
                accounts.enable_chatgpt(host_id(settings.config_dir), http)
            env = os.environ if settings.use_env_keys else None  # opt-in only (#24)

            def usable(c: BrainConfig) -> bool:
                return accounts.usable(c) or has_key(c, env)

            try:
                names = choose(config, wanted, usable)
            except LookupError as exc:
                print(f"{BAD} {exc.args[0]}")
                return 1
            providers = {c.provider_name for c in config.brains.values()} | {"tavily", "github"}
            secrets = [key for p in sorted(providers) if (key := accounts.api_key(p))]

            def build(c: BrainConfig) -> BrainProvider:
                return build_brain(c, env, keys=accounts.auth)

            eval_tools = standard_tools(
                http,
                lambda: accounts.api_key("tavily"),
                OwnSearch(http) if settings.search == "own" else None,
            )
            online = await reachable(http)
        which = ", ".join(
            f"{n} ({config.brains[n].provider_name}/{config.brains[n].model})" for n in names
        )
        print(f"Verifying spec §17 on {which}: {len(checks)} checks")
        if offline:
            print(f"{NOTE} Scripted brains: this checks Enzo's own machinery, not a model.")
        print(f"{NOTE} Throwaway workspace and database: your chats, memory and files are safe.")
        report = await run_checks(
            names,
            checks,
            config=config,
            build=build,
            database_url=url,
            eval_tools=eval_tools,
            online=online,
            secrets=secrets,
            folder=folder,
            scripted=offline,
        )
    json_path, md_path = save(report, folder)
    print()
    for name, box, status in report.boxes():
        print(f"  {MARK[status]:<10} {name:<14} {box.split(':', 1)[0]}")
    print(f"\nReport: {shown(md_path)}\n        {shown(json_path)}")
    if not report.ok:
        print(f"{BAD} Some checks failed: the report says why, with the evidence.")
        return 1
    return 0


async def run_checks(  # noqa: PLR0913 - keyword-only run settings
    names: Sequence[str],
    checks: Sequence[Check],
    *,
    config: BrainsConfig,
    build: BrainFactory,
    database_url: str,
    eval_tools: ToolsFactory,
    online: bool,
    secrets: Sequence[str],
    folder: Path,
    scripted: bool,
    progress: Callable[[CheckRun], None] | None = None,
) -> VerifyReport:
    started = datetime.now(UTC)
    show = progress or _progress
    results: list[CheckRun] = []
    async with throwaway_database(database_url) as url:
        store = Store.from_url(url)
        try:
            ctxs = [
                Ctx(
                    brain=name,
                    config=config,
                    build=build,
                    store=store,
                    database_url=database_url,
                    tools=tools_for(offline_http()),
                    eval_tools=eval_tools,
                    online=online,
                    folder=folder / name,
                    log_file=folder / "verify.log",
                    secrets=secrets,
                )
                for name in names
            ]
            for check in checks:
                if check.across is not None:
                    run = await _one(check, " + ".join(names), check.across(ctxs), secrets)
                    results.append(run)
                    show(run)
                    continue
                assert check.run is not None  # noqa: S101 - a check is one or the other
                for ctx in ctxs:
                    run = await _one(check, ctx.brain, check.run(ctx), secrets)
                    results.append(run)
                    show(run)
        finally:
            await store.close()
    return VerifyReport(
        run_id=folder.name,
        enzo_version=__version__,
        tasks_version=tasks.VERSION,
        started_at=started,
        finished_at=datetime.now(UTC),
        scripted=scripted,
        brains=[
            BrainInfo(
                name=n,
                provider=config.brains[n].provider_name,
                model=config.brains[n].model,
                api=config.brains[n].api,
            )
            for n in names
        ],
        results=results,
    )


async def _one(
    check: Check, brain: str, work: Coroutine[Any, Any, Finding], secrets: Sequence[str]
) -> CheckRun:
    """One check on one brain, in a fresh context; a crash is an error with its reason."""
    began = time.perf_counter()
    runner = asyncio.create_task(work, context=contextvars.Context())
    try:
        finding = await runner
    except Exception as exc:  # the check itself broke: say so, go on with the next
        finding = Finding(status="error", reason=redact(f"{type(exc).__name__}: {exc}", secrets))
    return CheckRun(
        check=check.name,
        box=check.box,
        proves=check.proves,
        brain=brain,
        status=finding.status,
        reason=finding.reason,
        evidence=finding.evidence,
        files=finding.files,
        seconds=time.perf_counter() - began,
        spend=finding.spend,
    )


def _progress(run: CheckRun) -> None:
    print(f"  {MARK[run.status]:<10} {run.check:<14} {run.brain}: {run.reason}", flush=True)


def new_run_id(folder: Path) -> str:
    base = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_id, n = base, 1
    while (folder / run_id).exists():
        n += 1
        run_id = f"{base}-{n}"
    return run_id


__all__ = ["CHECKS", "main", "markdown", "run_checks"]
