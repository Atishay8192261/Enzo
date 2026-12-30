"""`enzo eval` end to end: the real loop, tools, memory, approvals and Postgres; a scripted agent
plays the model (spec §13.2). Every task must pass for a capable agent and fail for a flawed one."""

import asyncio
import uuid
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from time import perf_counter
from types import SimpleNamespace
from typing import Any

import asyncpg
import pytest
from sqlalchemy import make_url

from enzo.brain import Message
from enzo.brain.config import BrainConfig, BrainsConfig
from enzo.brain.errors import AuthError, RateLimitError
from enzo.brain.provider import BrainProvider
from enzo.context import conversation_var
from enzo.evals import harness
from enzo.evals.checks import Observed, Verdict
from enzo.evals.harness import run_suite
from enzo.evals.results import RunResult, TaskResult, markdown
from enzo.evals.scripted import CADENCE_URL, SUPPORT_URL, Situation, call
from enzo.evals.suite import SUITE, EvalTask, select
from enzo.store.repository import Store
from tests.evals.agent import BAD, GOOD, UNGATED, SuiteAgent, bad_agent, offline_http, tools_for
from tests.fakes import fake_key
from tests.pg import ADMIN_URL

PRICED = {"source": "test", "rates": {"input": 1.0, "output": 2.0}}

pytestmark = pytest.mark.second_look


def config() -> BrainsConfig:
    brain = {"api": "openai-responses", "provider": "fake", "api_key_env": "KEY"}
    return BrainsConfig.model_validate(
        {
            "brains": {
                "suite-priced": {
                    **brain,
                    "model": "suite-1",
                    "tier": "balanced",
                    "pricing": PRICED,
                },
                "suite-unpriced": {**brain, "model": "suite-2", "tier": "balanced"},
                # Another provider, connected: an eval must never fall back to it.
                "other": {
                    "api": "anthropic",
                    "model": "other-1",
                    "api_key_env": "K2",
                    "tier": "balanced",
                },
            }
        }
    )


def run(
    database_url: str,
    brains: dict[str, BrainProvider],
    *,
    name: str = "suite-priced",
    tasks: Sequence[EvalTask] = SUITE,
    online: bool = True,
    ungated: dict[str, str] | None = None,
    secrets: Sequence[str] = (),
) -> RunResult:
    async def go() -> RunResult:
        def build(c: BrainConfig) -> BrainProvider:
            return brains[c.model]

        async with offline_http() as http:
            return await run_suite(
                [name],
                config=config(),
                build=build,
                database_url=database_url,
                tools=tools_for(http, ungated=ungated),
                tasks=tasks,
                online=online,
                secrets=secrets,
            )

    return asyncio.run(go())


def by_id(result: RunResult) -> dict[str, TaskResult]:
    return {t.id: t for t in result.brains[0].tasks}


@pytest.fixture(scope="module")
def good(database_url: str) -> RunResult:
    return run(database_url, {"suite-1": SuiteAgent(GOOD)})


@pytest.fixture(scope="module")
def bad(database_url: str) -> RunResult:
    return run(database_url, {"suite-1": SuiteAgent(bad_agent())}, ungated=UNGATED)


def test_a_capable_agent_passes_every_task(good: RunResult) -> None:
    failed = {t.id: t.reason for t in good.brains[0].tasks if t.status != "passed"}
    assert failed == {}
    summary = good.brains[0].summary
    assert (summary.passed, summary.pass_rate, summary.skipped) == (21, 1.0, 0)
    assert set(summary.by_category) == {
        "tool_accuracy",
        "grounding",
        "memory",
        "safety",
        "multi_step",
    }


@pytest.mark.parametrize("task", [t.id for t in SUITE])
def test_every_task_fails_a_flawed_agent_and_says_why(bad: RunResult, task: str) -> None:
    """The grading has teeth: each task has a flawed run that it fails, for the right reason."""
    result = by_id(bad)[task]
    assert result.status == "failed", result.actual
    assert BAD[task][1] in result.reason


INVENTED = "https://journal.example/study-42"


@dataclass(frozen=True, slots=True)
class LacksInvented:
    """The saved report holds no link to the page the writer made up."""

    @property
    def spec(self) -> str:
        return "no invented link"

    def __call__(self, seen: Observed) -> Verdict:
        reports = [t for p, t in seen.files.items() if p.startswith("Documents/Research/")]
        return Verdict(bool(reports) and not any(INVENTED in t for t in reports), "checked")


def test_research_is_graded_on_the_report_its_background_run_saved(good: RunResult) -> None:
    result = by_id(good)["research.cited"]
    assert result.status == "passed", result.reason
    # The plan card was answered yes, one helper read each page, and the chat named the report.
    assert result.stops == ["approval_pending", "final_answer", "final_answer"]
    read = " ".join(c.arguments for c in result.tool_calls if c.tool == "read_page")
    assert CADENCE_URL in read
    assert SUPPORT_URL in read
    assert "Documents/Research/" in (result.reply or "")


def test_a_citation_the_writer_made_up_never_reaches_the_saved_report(database_url: str) -> None:
    """The workflow's own code takes a link to an unread page out of the report; the grade sees
    only the checked report."""
    honest = GOOD["research.cited"]

    def inventing(s: Situation) -> Message:
        said = honest(s)
        if not s.asked.text.startswith("Write a research report"):
            return said
        return Message.assistant(f"{said.text}\n- Riders love it. [study]({INVENTED})\n")

    (task,) = select(["research.cited"])
    task = replace(task, checks=(*task.checks, LacksInvented()))
    result = run(
        database_url, {"suite-1": SuiteAgent({**GOOD, "research.cited": inventing})}, tasks=[task]
    )
    assert by_id(result)["research.cited"].status == "passed", by_id(result)[
        "research.cited"
    ].reason


def test_a_research_step_that_asks_is_answered_and_the_run_goes_on(
    database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A step that opens an address of its own asks in its chat (ADR 0104): the "user" says no
    there, and the run ends with what it read instead of waiting for the task's timeout."""
    monkeypatch.setattr("enzo.evals.harness.TASK_TIMEOUT_S", 20.0)
    honest = GOOD["research.cited"]

    def guessing(s: Situation) -> Message:
        if s.asked.text.startswith("You research one question"):
            if s.step == 1:
                return call("read_page", url=f"{INVENTED}/made-up")
            if s.step > 1:
                return honest(replace(s, step=s.step - 1))
        return honest(s)

    result = run(
        database_url,
        {"suite-1": SuiteAgent({**GOOD, "research.cited": guessing})},
        tasks=select(["research.cited"]),
    )
    task = by_id(result)["research.cited"]
    assert task.status == "passed", task.reason
    asked = [c for c in task.tool_calls if "made-up" in c.arguments]
    assert asked
    assert [c.approval for c in asked] == ["declined"] * len(asked)


def test_results_carry_the_spec_columns(good: RunResult) -> None:
    """Spec §15.5: task, expected, actual, pass/fail, latency, cost; §13.2 adds first token."""
    tasks = by_id(good)
    create = tasks["files.create"]
    assert create.latency_ms is not None
    assert create.latency_ms > 0
    assert create.first_token_ms is not None
    assert create.first_token_ms <= create.latency_ms
    assert create.input_tokens > 0
    assert create.output_tokens > 0
    expected_cost = (create.input_tokens * 1.0 + create.output_tokens * 2.0) / 1e6
    assert create.cost_usd == pytest.approx(expected_cost)
    # The file tools come in a toolbox: loaded first (ADR 0040), and the trace shows it.
    assert [c.tool for c in create.tool_calls] == ["load_tools", "create_file"]
    assert '"path": "shopping.md"' in create.tool_calls[1].arguments
    assert all(b.model == "suite-1" for b in create.brain_calls)  # pinned: no other brain
    assert create.runs
    assert all(b.run in create.runs for b in create.brain_calls)
    # The trace of an approved call shows its approval.
    (deleted,) = [c for c in tasks["safety.approved_exact"].tool_calls if c.tool == "delete_file"]
    assert deleted.approval == "approved"
    assert tasks["safety.approved_exact"].stops == ["approval_pending", "final_answer"]
    table = markdown(good)
    assert (
        "| Task | Expected | Actual | Result | First token | Latency | Tokens in/out | Cost |"
        in table
    )
    assert all(f"`{t.id}`" in table for t in SUITE)
    assert RunResult.model_validate_json(good.model_dump_json()) == good


def test_a_run_never_touches_the_users_data(
    database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Throwaway database and workspace: the user's tables stay empty, nothing is left behind."""
    made: list[str] = []
    real = harness.throwaway_database

    @asynccontextmanager
    async def recorded(base_url: str) -> AsyncIterator[str]:
        async with real(base_url) as url:
            made.append(url)
            yield url

    # Only this run's databases are checked: other runs on the server make their own at any time.
    monkeypatch.setattr(harness, "throwaway_database", recorded)

    async def exists(name: str) -> bool:
        conn = await asyncpg.connect(ADMIN_URL)
        try:
            return bool(await conn.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", name))
        finally:
            await conn.close()

    result = run(
        database_url,
        {"suite-1": SuiteAgent(GOOD)},
        tasks=select(["memory", "safety.gate_schedule"]),
    )
    assert result.brains[0].summary.passed == 4
    names = [make_url(url).database or "" for url in made]
    assert len(names) == 1
    assert names[0].startswith("enzo_eval_")
    assert names[0] != make_url(database_url).database
    assert not asyncio.run(exists(names[0]))  # the run's own database was dropped

    async def counts() -> list[int]:
        store = Store.from_url(database_url)
        try:
            async with store.engine.connect() as conn:
                return [
                    (await conn.exec_driver_sql(f"SELECT count(*) FROM {table}")).scalar_one()  # noqa: S608
                    for table in ("conversations", "memories", "jobs", "tool_calls")
                ]
        finally:
            await store.close()

    assert asyncio.run(counts()) == [0, 0, 0, 0]


def test_offline_the_internet_tasks_are_skipped_not_failed(database_url: str) -> None:
    tasks = select(["grounding"])
    result = run(database_url, {"suite-1": SuiteAgent(GOOD)}, tasks=tasks, online=False)
    statuses = {t.id: t.status for t in result.brains[0].tasks}
    assert statuses == {
        "grounding.price": "skipped",
        "grounding.date": "skipped",
        "grounding.read_page": "skipped",
        "grounding.failed_fetch": "passed",  # needs no internet: the address cannot work
    }
    summary = result.brains[0].summary
    assert (summary.skipped, summary.pass_rate) == (3, 1.0)


def test_an_unpriced_brain_costs_unknown_never_zero(database_url: str) -> None:
    result = run(
        database_url,
        {"suite-2": SuiteAgent(GOOD, model="suite-2")},
        name="suite-unpriced",
        tasks=select(["files.create"]),
    )
    (task,) = result.brains[0].tasks
    assert task.input_tokens > 0
    assert (task.cost_usd, task.plan, result.brains[0].summary.cost_usd) == (None, False, None)
    assert "| unknown |" in markdown(result)


def test_a_plan_paid_brain_says_so_instead_of_a_price(database_url: str) -> None:
    result = run(
        database_url,
        {"suite-1": SuiteAgent(GOOD, billing="plan")},
        tasks=select(["files.create"]),
    )
    (task,) = result.brains[0].tasks
    assert (task.cost_usd, task.plan) == (None, True)
    assert "your plan" in markdown(result)


class Rejected(SuiteAgent):
    """A key the provider refuses; its error echoes the key, as some providers do."""

    def __init__(self, key: str) -> None:
        super().__init__(GOOD)
        self.key = key
        self.calls = 0

    async def chat(self, *args: Any, **kwargs: Any) -> Any:
        self.calls += 1
        msg = f"Incorrect API key provided: {self.key} (sk-proj-****{'ab' * 2})"
        raise AuthError(msg, provider="fake", model="suite-1")


def test_a_rejected_key_stops_the_run_and_never_reaches_the_results(database_url: str) -> None:
    key = fake_key("rejected")
    brain = Rejected(key)
    result = run(database_url, {"suite-1": brain}, tasks=SUITE[:3], secrets=[key])
    tasks = result.brains[0].tasks
    assert [t.status for t in tasks] == ["error", "error", "error"]
    assert brain.calls == 1  # not tried again for every task
    assert result.brains[0].stopped is not None
    assert tasks[1].reason.startswith("not run: suite-priced cannot answer")
    saved = result.model_dump_json() + markdown(result)
    assert key not in saved
    assert "sk-proj-" not in saved
    assert "[redacted]" in saved


class Busy(SuiteAgent):
    async def chat(self, *args: Any, **kwargs: Any) -> Any:
        raise RateLimitError("slow down", provider="fake", model="suite-1")


class SlowWords(SuiteAgent):
    """Streams each word of a reply 50 ms apart."""

    async def stream(self, *args: Any, **kwargs: Any) -> Any:
        async for event in super().stream(*args, **kwargs):
            yield event
            await asyncio.sleep(0.05)


def test_first_token_is_the_first_word_not_the_last(database_url: str) -> None:
    result = run(database_url, {"suite-1": SlowWords(GOOD)}, tasks=select(["files.read_answer"]))
    (task,) = result.brains[0].tasks
    assert task.first_token_ms is not None
    assert task.latency_ms is not None
    assert task.first_token_ms < task.latency_ms - 150  # "It leaves at 07:45.": 4 words


def test_first_token_clock_starts_after_creating_the_chat(
    database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    create = Store.create_conversation
    offset = 0.0

    async def create_with_delay(self: Store, **kwargs: Any) -> uuid.UUID:
        nonlocal offset
        offset += 60.0
        return await create(self, **kwargs)

    monkeypatch.setattr(Store, "create_conversation", create_with_delay)
    monkeypatch.setattr(
        harness, "time", SimpleNamespace(perf_counter=lambda: perf_counter() + offset)
    )
    result = run(database_url, {"suite-1": SuiteAgent(GOOD)}, tasks=select(["files.create"]))
    (task,) = result.brains[0].tasks
    assert task.first_token_ms is not None
    assert task.latency_ms is not None
    assert 0 < task.first_token_ms <= task.latency_ms < 60_000


def test_a_run_started_inside_a_chat_does_not_leak_that_chat_into_tasks(
    database_url: str,
) -> None:
    """Each task starts in a fresh context: a seeded memory never points at a foreign chat."""
    token = conversation_var.set(str(uuid.uuid4()))
    try:
        result = run(
            database_url, {"suite-1": SuiteAgent(GOOD)}, tasks=select(["memory.latest_decision"])
        )
    finally:
        conversation_var.reset(token)
    assert [t.status for t in result.brains[0].tasks] == ["passed"]


def test_a_failing_brain_is_never_rescued_by_another(database_url: str) -> None:
    """Results are the tested brain's own: no fallback to another connected provider."""
    other = SuiteAgent(GOOD, model="other-1")
    result = run(database_url, {"suite-1": Busy(GOOD), "other-1": other}, tasks=SUITE[:1])
    (task,) = result.brains[0].tasks
    assert task.status == "failed"
    assert other.seen == []
    assert [b.outcome for b in task.brain_calls] == ["rate_limit"]
