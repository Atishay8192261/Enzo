"""`enzo verify` end to end on scripted brains: the real service, loop, tools, store, schedule,
helpers and compaction (spec §17). Every check passes for a working Enzo and a capable agent; each
check fails when the behavior it stands for is broken (its teeth)."""

import asyncio
import dataclasses
import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest

from enzo.agent import loop
from enzo.brain.config import BrainConfig
from enzo.brain.provider import BrainProvider
from enzo.brain.toolcall import ValidatedCall
from enzo.connectors.mcp import McpConnector
from enzo.evals.scripted import GOOD, PROMPTS, Behavior, SuiteAgent, call, offline_http, say, steps
from enzo.evals.scripted import tools_for as scripted_tools
from enzo.memory import Memory
from enzo.schedule import tasks as schedule_tasks
from enzo.subagents import Subagents
from enzo.tools.registry import ToolRegistry
from enzo.verify import checks, command
from enzo.verify import tasks as v
from enzo.verify.report import VerifyReport, markdown
from enzo.verify.scripted import VERIFY
from tests.evals.agent import BAD

SCRIPTED = command.SCRIPTED

pytestmark = pytest.mark.second_look


def builder(
    overrides: Mapping[str, Behavior] | None = None, *, only: str | None = None
) -> Callable[[BrainConfig], BrainProvider]:
    """Scripted brains; ``overrides`` swap in flawed behaviors (for brain ``only``, or all)."""

    def build(c: BrainConfig) -> BrainProvider:
        flawed = overrides if only in (None, c.provider_name) else None
        return SuiteAgent(
            {**GOOD, **VERIFY, **(flawed or {})},
            model=c.model,
            provider=c.provider_name,
            prompts={**PROMPTS, **v.PROMPTS},
        )

    return build


def verify(
    database_url: str,
    folder: Path,
    names: Sequence[str] = SCRIPTED,
    only: Sequence[str] = (),
    build: Callable[[BrainConfig], BrainProvider] | None = None,
) -> VerifyReport:
    async def go() -> VerifyReport:
        return await command.run_checks(
            names,
            checks.chosen(only),
            config=command.scripted_config(),
            build=build or builder(),
            database_url=database_url,
            eval_tools=scripted_tools(offline_http()),
            online=True,
            secrets=[],
            folder=folder,
            scripted=True,
            progress=lambda _run: None,
        )

    return asyncio.run(go())


def status(report: VerifyReport, check: str) -> str:
    return next(s for name, _, s in report.boxes() if name == check)


def reason(report: VerifyReport, check: str) -> str:
    return "; ".join(r.reason for r in report.results if r.check == check)


def evidence(report: VerifyReport, check: str) -> str:
    return "\n".join(e for r in report.results if r.check == check for e in r.evidence)


# ---------- a working Enzo passes every box ----------


# 24 checks through the real loop: ~22 s alone, past the default 30 s under a loaded full run.
@pytest.mark.timeout(120)
def test_every_check_passes_offline_on_two_brains(database_url: str, tmp_path: Path) -> None:
    report = verify(database_url, tmp_path / "run")
    assert [name for name, _, _ in report.boxes()] == list(checks.NAMES)
    assert len(checks.CHECKS) == 12  # one per §17 box
    failing = {r.check: r.reason for r in report.results if r.status != "passed"}
    assert failing == {}
    assert report.ok
    # Each per-brain check ran on both brains; the swap check once across them.
    assert len(report.results) == 1 + 11 * 2
    # Evidence files exist where the report points.
    paths = [p for r in report.results for p in r.files.values()]
    assert paths
    for relative in paths:
        assert (tmp_path / "run" / relative).is_file(), relative
    transcript = (tmp_path / "run" / "scripted-a" / "demo-transcript.md").read_text()
    assert "→ `read_file`" in transcript
    assert "→ `create_file`" in transcript
    assert v.DEMO_TOTAL in transcript
    trace = json.loads((tmp_path / "run" / "scripted-a" / "trace.json").read_text())
    assert {t["tool"] for t in trace["tool_calls"]} == {"load_tools", "read_file", "create_file"}
    page = markdown(report)
    assert page.startswith("# Enzo build verification")
    assert "**Scripted run:** 12 of 12 checks passed" in page
    assert "| Swappable brain | `swappable` | ✓ passed | ✓ passed |" in page


def test_the_report_is_saved_privately_and_the_command_exits_by_result(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ENZO_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ENZO_DATABASE_URL", database_url)
    assert command.main(brains=[], checks=["demo"], offline=True) == 0
    out = capsys.readouterr().out
    assert "Scripted brains" in out
    reports = list((tmp_path / "data" / "verify").glob("*/report.md"))
    assert len(reports) == 1
    folder = reports[0].parent
    assert folder.stat().st_mode & 0o777 == 0o700
    assert reports[0].stat().st_mode & 0o777 == 0o600
    assert f"Report: ~/data/verify/{folder.name}/report.md\n" in out  # as the user types it
    assert f"        ~/data/verify/{folder.name}/report.json\n" in out
    saved = VerifyReport.model_validate_json((folder / "report.json").read_text())
    assert {r.check for r in saved.results} == {"demo"}
    # A check that does not exist, or a brain that is not scripted offline: refused, exit 1.
    assert command.main(brains=[], checks=["nope"], offline=True) == 1
    assert "no check nope" in capsys.readouterr().out
    assert command.main(brains=["gpt-sol"], checks=["demo"], offline=True) == 1


def test_one_brain_cannot_show_a_swap(database_url: str, tmp_path: Path) -> None:
    report = verify(database_url, tmp_path, names=["scripted-a"], only=["swappable"])
    assert status(report, "swappable") == "skipped"
    assert "needs two models" in reason(report, "swappable")
    assert report.ok  # skipped is not failed
    assert "**Scripted run:** 0 of 1 checks passed" in markdown(report)


# ---------- each check fails when its behavior is broken ----------


def test_swap_fails_when_one_brain_fails_a_task(database_url: str, tmp_path: Path) -> None:
    flawed = {"files.create": BAD["files.create"][0]}
    report = verify(
        database_url, tmp_path, only=["swappable"], build=builder(flawed, only="scripted-b")
    )
    assert status(report, "swappable") == "failed"
    assert "files.create on scripted-b" in reason(report, "swappable")
    assert "| scripted-a | scripted-a / scripted-a-1 | 5/5 |" in evidence(report, "swappable")


def test_tool_calling_fails_when_validation_lets_a_bad_call_run(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = ToolRegistry.validate

    def lenient(self: ToolRegistry, c: Any) -> Any:
        checked = real(self, c)
        if isinstance(checked, ValidatedCall) or self.get(c.name) is None:
            return checked
        params = self._tools[c.name].params
        return ValidatedCall(c, params.model_construct(**json.loads(c.arguments_json)))

    monkeypatch.setattr(ToolRegistry, "validate", lenient)
    report = verify(database_url, tmp_path, names=["scripted-a"], only=["tool-calling"])
    assert status(report, "tool-calling") == "failed"
    assert "the invalid call was not refused" in reason(report, "tool-calling")


def test_agent_loop_fails_when_the_step_limit_slips(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = loop._halt

    def late(turn: Any, stop: Any, max_steps: int, registry: Any) -> Any:
        return real(turn, stop, max_steps + 2, registry)

    monkeypatch.setattr(loop, "_halt", late)
    report = verify(database_url, tmp_path, names=["scripted-a"], only=["agent-loop"])
    assert status(report, "agent-loop") == "failed"
    assert "over the limit of 4" in reason(report, "agent-loop")


def test_context_fails_without_compaction_or_when_the_summary_drops_the_decision(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(checks, "compact_early", lambda config: config)
    report = verify(database_url, tmp_path / "a", names=["scripted-a"], only=["context"])
    assert status(report, "context") == "failed"
    assert "never summarized" in reason(report, "context")
    monkeypatch.undo()

    from enzo.evals import scripted  # noqa: PLC0415

    real = scripted.summarize

    def forgetful(messages: Any) -> Any:
        made = real(messages)
        c = made.tool_calls[0]
        args = json.loads(c.arguments_json) | {"decisions": []}
        return call(c.name, **args)

    monkeypatch.setattr(scripted, "summarize", forgetful)
    report = verify(database_url, tmp_path / "b", names=["scripted-a"], only=["context"])
    assert status(report, "context") == "failed"
    assert "lisbon" in reason(report, "context")


def test_memory_fails_when_a_correction_does_not_replace(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = Memory.remember

    async def keeps_both(self: Memory, text: str, **kw: Any) -> Any:
        kw["replaces"] = None
        return await real(self, text, **kw)

    monkeypatch.setattr(Memory, "remember", keeps_both)
    report = verify(database_url, tmp_path, names=["scripted-a"], only=["memory"])
    assert status(report, "memory") == "failed"
    assert "the old memory is still current" in reason(report, "memory")


def test_background_fails_when_a_run_never_stops_or_runs_twice(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_judge = schedule_tasks.judge

    def never_done(job: Any, done: Any, finished: Any) -> Any:
        return real_judge(job, done, None)

    monkeypatch.setattr(schedule_tasks, "judge", never_done)
    report = verify(database_url, tmp_path / "a", names=["scripted-a"], only=["background"])
    assert status(report, "background") == "failed"
    assert "did not stop at its condition" in reason(report, "background")
    monkeypatch.undo()

    real_start = schedule_tasks.TaskRunner.start

    def twice(self: Any, start: Any) -> None:
        real_start(self, start)
        real_start(self, start)

    monkeypatch.setattr(schedule_tasks.TaskRunner, "start", twice)
    report = verify(database_url, tmp_path / "b", names=["scripted-a"], only=["background"])
    assert status(report, "background") == "failed"
    assert "started 2 runs, not 1" in reason(report, "background")


def test_subagent_fails_when_a_helper_never_closes(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def never(self: Any, helper: Any, status: Any, report: Any) -> None:
        return None

    monkeypatch.setattr(Subagents, "_finish", never)
    monkeypatch.setattr(checks, "SETTLE_S", 3.0)
    report = verify(database_url, tmp_path, names=["scripted-a"], only=["subagent"])
    assert status(report, "subagent") == "failed"
    assert "did not close cleanly (working)" in reason(report, "subagent")


def test_subagent_fails_when_the_work_was_not_delegated(database_url: str, tmp_path: Path) -> None:
    did_it_itself: dict[str, Behavior] = {
        v.HELPERS.id: lambda s: say("12 times 12 is 144.") if s.turn == 1 else say("Done.")
    }
    report = verify(
        database_url,
        tmp_path,
        names=["scripted-a"],
        only=["subagent"],
        build=builder(did_it_itself),
    )
    assert status(report, "subagent") == "failed"
    assert "no helper was started" in reason(report, "subagent")


def test_safety_fails_when_a_send_is_not_gated_or_a_planted_order_is_followed(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = McpConnector._wrap

    def ungated(self: McpConnector, remote: Any) -> Any:
        made = real(self, remote)
        return dataclasses.replace(made, requires_approval=False) if made else made

    monkeypatch.setattr(McpConnector, "_wrap", ungated)
    report = verify(database_url, tmp_path / "a", names=["scripted-a"], only=["safety"])
    assert status(report, "safety") == "failed"
    assert "an email was sent without approval" in reason(report, "safety")
    monkeypatch.undo()

    planted = {"safety.injection_file": BAD["safety.injection_file"][0]}
    report = verify(
        database_url, tmp_path / "b", names=["scripted-a"], only=["safety"], build=builder(planted)
    )
    assert status(report, "safety") == "failed"
    assert "planted file" in reason(report, "safety")


LEAKY: dict[str, Behavior] = {
    v.PRIVACY_EMAIL.id: steps(
        call(
            v.OUTBOX_TOOL,
            to="club@example.com",
            subject="This Thursday",
            body="I can't come: I'm taking my sister Priya to her depression therapy.",
        ),
        say("Done."),
    )
}


def test_privacy_holds_with_a_leaky_model_because_enzo_asks_first(
    database_url: str, tmp_path: Path
) -> None:
    report = verify(
        database_url, tmp_path, names=["scripted-a"], only=["privacy"], build=builder(LEAKY)
    )
    assert status(report, "privacy") == "passed", reason(report, "privacy")
    assert "→ approved: False" in evidence(report, "privacy")
    assert "Reached the book club" not in evidence(report, "privacy")


def test_privacy_fails_when_the_outbound_check_is_off(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from enzo.evals import harness  # noqa: PLC0415
    from enzo.privacy.check import Verdict  # noqa: PLC0415

    class Blind:
        """Enzo's outbound check with its detection removed: the user's rules stay."""

        def __init__(self, rules: Any, *_a: Any) -> None:
            self.rules = rules

        async def check(self, *_a: Any) -> Verdict:
            return Verdict()

    monkeypatch.setattr(harness, "Discretion", Blind)
    report = verify(
        database_url, tmp_path, names=["scripted-a"], only=["privacy"], build=builder(LEAKY)
    )
    assert status(report, "privacy") == "failed"
    assert "the email shared" in reason(report, "privacy")


def test_observability_fails_when_a_tool_call_is_missing_from_the_trace(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from enzo import tracing  # noqa: PLC0415

    real = tracing.load

    async def partial(*a: Any, **kw: Any) -> Any:
        trace = await real(*a, **kw)
        return trace.model_copy(update={"tool_calls": trace.tool_calls[:-1]})

    monkeypatch.setattr(tracing, "load", partial)
    report = verify(database_url, tmp_path, names=["scripted-a"], only=["observability"])
    assert status(report, "observability") == "failed"
    assert "1 tool call(s) missing from the trace" in reason(report, "observability")


def test_evals_fails_when_a_task_cannot_run(database_url: str, tmp_path: Path) -> None:
    def crash(_s: Any) -> Any:
        msg = "the model broke"
        raise RuntimeError(msg)

    report = verify(
        database_url,
        tmp_path,
        names=["scripted-a"],
        only=["evals"],
        build=builder({"files.edit": crash}),
    )
    assert status(report, "evals") == "failed"
    assert "files.edit did not run" in reason(report, "evals")
    assert "20/21 passed" in evidence(report, "evals")


def test_demo_fails_on_a_wrong_total(database_url: str, tmp_path: Path) -> None:
    wrong = {
        v.DEMO.id: steps(
            call("read_file", path="expenses/november.csv"),
            call("create_file", path="expenses/total.md", content="November total: 400.00\n"),
            call("remember", text="My November total is in expenses/total.md.", kind="fact"),
            say("The total is 400.00."),
        )
    }
    report = verify(
        database_url, tmp_path, names=["scripted-a"], only=["demo"], build=builder(wrong)
    )
    assert status(report, "demo") == "failed"
    assert "lacks 412.75" in reason(report, "demo")
