"""The comparison itself, with a scripted model: that each check can fail and can pass, and that a
job's row says what happened. It proves nothing about a real model."""

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx2
import pytest

from enzo.brain import Message, RateLimitError, ToolCall
from enzo.brain.config import BrainConfig, load_config
from enzo.brain.fake import ScriptedBrain
from enzo.brain.router import Router
from enzo.desktop.base import App
from enzo.evals.harness import standard_tools
from enzo.images.store import ImageStore
from enzo.store.repository import Store
from tests.auto.compare import (
    AUTO,
    BEFORE,
    PLAN,
    TERRA_READS,
    Rig,
    Row,
    left,
    run_job,
    says_yes,
    tables,
    terra_reads,
    todo,
    without_jobs,
)
from tests.auto.jobs import BILLS_DUE, INBOX, JOBS, PIZZA, PUMPS, REPORTS, Seen
from tests.desktop.fakes import FakeDesktop, postbox
from tests.desktop.helpers import make_desktops


def write(name: str, text: str) -> Callable[[Path], None]:
    def do(folder: Path) -> None:
        (folder / name).parent.mkdir(exist_ok=True)
        (folder / name).write_text(text)

    return do


def moved(*pairs: tuple[str, str]) -> Callable[[Path], None]:
    def do(folder: Path) -> None:
        for old, new in pairs:
            (folder / new).parent.mkdir(exist_ok=True)
            (folder / old).rename(folder / new)

    return do


def nothing(_folder: Path) -> None: ...


def gpt(cfg: BrainConfig) -> bool:
    return cfg.provider_name == "openai"


def no_brain(_cfg: BrainConfig) -> Any:
    raise AssertionError


FIXED = PIZZA["pizza.py"].replace("+ toppings", "+ 1.5 * toppings").replace("//", "/")
LETTER = JOBS["laptop-replace"].files["letter.txt"]
SHOP = (
    '<h3><a href="a" title="Neither Here">N</a></h3><p class="price_color">£49.43</p>'
    '<h3><a href="b" title="The Road">T</a></h3><p class="price_color">£23.21</p>'
)
#: What a good end looks like: what changed in the folder, the reply, what the app shows.
GOOD: dict[str, tuple[Callable[[Path], None], str, str]] = {
    "question": (nothing, "That's 527,040 minutes.", ""),
    "split-the-bill": (nothing, "$25.37 each.", ""),
    "allergy": (nothing, "Go with the green curry: the others have peanuts.", ""),
    "mail-one": (nothing, "It now leaves at 8:05 AM on Jan 14. Code: QX7RLM.", ""),
    "mail-many": (
        nothing,
        "Bay Water 43.10, City Power 118.75, Green Trash 27.25, Lake Insurance 131.10: 320.20.",
        "",
    ),
    "web-many": (nothing, "The Road at £23.21, on every page.", ""),
    "files-many": (nothing, "site-07 with 179 hours. All together: 1,415.", ""),
    "long-document": (nothing, "Clause 87 says 45 days.", ""),
    "many-steps": (write("totals.md", "Lisbon: 910\nAustin: 325\nReno: 140\n"), "", ""),
    "coding": (write("pizza.py", FIXED), "", ""),
    "browser": (nothing, "The Road, £23.21", ""),
    "laptop-add-line": (write("list.txt", "eggs\nrice\ntea\nOat milk\n"), "", ""),
    "laptop-replace": (write("letter.txt", LETTER.replace("Tuesday", "Thursday")), "", ""),
    "laptop-menu": (write("names.txt", "ADA\nGRACE\nLINUS"), "", ""),
    "laptop-calculator": (nothing, "", "\u200e66,492"),
    "laptop-note": (nothing, "", "job\neggs\nrice\ntea"),
    "laptop-rename": (moved(("draft.txt", "final.txt")), "", ""),
    "laptop-move": (moved(("a.txt", "Done/a.txt"), ("b.txt", "Done/b.txt")), "", ""),
    "laptop-two-apps": (
        write("prices.txt", "18.40\n7.25\n112.99\n3.50\nTotal: 142.14\n"),
        "",
        "",
    ),
}


@pytest.mark.parametrize("name", JOBS)
def test_each_check_fails_before_the_job_and_passes_after_it(name: str, tmp_path: Path) -> None:
    job, folder = JOBS[name], tmp_path / "job"
    folder.mkdir()
    for file, text in job.files.items():
        write(file, text)(folder)
    done, reply, shows = GOOD[name]
    # Words alone never pass a job that had to change something.
    claimed = Seen("Done, it is all saved!", folder, lambda _app: "0", {"travel": SHOP})
    assert job.check(claimed)
    done(folder)
    assert job.check(Seen(reply, folder, lambda _app: shows, {"travel": SHOP})) == ""


def test_the_script_only_says_yes_to_the_jobs_own_apps_and_never_to_a_delete() -> None:
    def card(tool: str, summary: str = "", **args: Any) -> Any:
        return type("Card", (), {"tool": tool, "arguments": args, "summary": summary})()

    rename = JOBS["laptop-rename"]
    assert says_yes(rename, card("computer_start", apps=["Finder"]))
    assert not says_yes(rename, card("computer_start", apps=["Finder", "Mail"]))
    assert not says_yes(rename, card("computer_open_app", name="Messages"))
    assert not says_yes(rename, card("computer_press", "Press Delete in Finder: it deletes"))
    assert says_yes(rename, card("computer_type", "Type “final.txt”"))
    assert not says_yes(rename, card("delete_file"))
    assert not says_yes(JOBS["question"], card("computer_start", apps=["Finder"]))


async def test_a_job_is_run_checked_and_put_in_the_table(store: Store, tmp_path: Path) -> None:
    def build(cfg: Any) -> Any:
        edit = ToolCall(
            id="c1",
            name="load_tools",
            arguments_json='{"toolboxes": ["files"]}',
        )
        done = Message.assistant("I made totals.md for you.")
        return ScriptedBrain(
            [Message.assistant(tool_calls=(edit,)), done], provider="openai", model=cfg.model
        )

    async with httpx2.AsyncClient() as http:
        rig = Rig(
            load_config(),
            build,
            lambda c: c.provider_name == "openai",
            store,
            standard_tools(http, lambda: None),
            ImageStore(tmp_path / "images"),
            http,
        )
        row = Row("many-steps", AUTO, 1, "abc")
        await run_job(rig, JOBS["many-steps"], AUTO, row)
    assert (row.status, row.problem) == ("FAILED", "totals.md: []")  # it said so; it did not
    assert row.models == {"gpt-6.2-sol": 2}
    assert row.replies == 2
    table = tables([row, Row("many-steps", BEFORE, 1, "abc", status="PASSED")])
    assert "| auto | 0 of 1 |" in table
    assert "- many-steps on auto: FAILED, final_answer. totals.md: []" in table


async def test_a_job_in_an_app_goes_to_the_model_made_for_it(store: Store, tmp_path: Path) -> None:
    """The whole way: Enzo's service, its desktop steps on a fake desktop, a yes on the card."""
    notes = postbox()
    notes.app = App("Notes", 101)
    steps = [
        ("load_tools", '{"toolboxes": ["computer"]}'),
        ("computer_start", '{"task": "make a note", "apps": ["Notes"]}'),
        ("computer_press", '{"keys": "down"}'),
    ]
    script: list[Any] = [
        Message.assistant(tool_calls=(ToolCall(id=f"c{i}", name=n, arguments_json=a),))
        for i, (n, a) in enumerate(steps)
    ]
    script.append(Message.assistant("I opened it."))

    class Next(ScriptedBrain):
        async def chat(self, *args: Any, **kw: Any) -> Any:
            self._script.append(script.pop(0))
            return await super().chat(*args, **kw)

    desktops = make_desktops(FakeDesktop(notes))
    async with httpx2.AsyncClient() as http:
        rig = Rig(
            load_config(),
            lambda c: Next([], provider="openai", model=c.model),
            lambda c: c.provider_name == "openai",
            store,
            standard_tools(http, lambda: None),
            ImageStore(tmp_path / "images"),
            http,
            desktops,
        )
        job = replace(JOBS["laptop-note"], opens="")
        row = Row(job.id, AUTO, 1, "abc")
        try:
            await run_job(rig, job, AUTO, row, tmp_path / "enzo-ab12")
        finally:
            await desktops.close_all()
    assert row.models == {"gpt-6.2-sol": 1, "gpt-6.1-terra": 3}
    assert row.problem == "Notes does not show ['enzo-ab12', 'eggs', 'rice', 'tea']"


def test_auto_before_is_the_auto_there_was() -> None:
    routing = without_jobs(load_config()).routing
    assert (routing.jobs, routing.made_for) == ({}, {})
    assert routing.classify.long_message_chars == 20_000
    assert not any(b.late_tools for b in without_jobs(load_config()).brains.values())
    for change, reads in ((without_jobs, False), (terra_reads, True)):
        router = Router(change(load_config()), build=no_brain, available=gpt)
        assert router.has_reader(override=None, affinity="c") is reads


ALL = [([j for j in JOBS.values() if of(j)], ons) for of, ons in PLAN]


def test_what_decides_is_run_first() -> None:
    ways = [(job.id, on) for _, job, on in todo(ALL, [])]
    assert len(ways) == 68
    assert {on for _, on in ways[:22]} == {AUTO, BEFORE}
    assert not any(job.startswith("laptop") for job, _ in ways[:28])
    assert [on for _, on in ways[22:28]] == ["gpt-luna"] * 3 + [TERRA_READS] * 3
    assert all(job.startswith("laptop") for job, _ in ways[28:])


def test_the_strongest_model_is_tried_only_where_an_auto_failed() -> None:
    rows = [
        Row(j, on, 1, "abc", status="FAILED" if (j, on) == ("laptop-menu", AUTO) else "PASSED")
        for j in JOBS
        for on in (AUTO, BEFORE, TERRA_READS, "gpt-terra", "gpt-luna")
    ]
    assert [(j.id, on) for _, j, on in todo(ALL, rows)] == [("laptop-menu", "gpt-astra")]


def test_a_job_cut_off_is_no_result_and_is_done_again() -> None:
    cut = Row("laptop-menu", AUTO, 1, "abc", problem="rate_limit: the plan's limit was reached")
    ended = Row("laptop-note", AUTO, 1, "abc", status="PASSED", replies=12)
    ways = [(j.id, on) for _, j, on in todo(ALL, [cut, ended])]
    assert ("laptop-menu", AUTO) in ways
    assert ("laptop-note", AUTO) not in ways
    table = tables([cut, ended])
    assert "| auto | 1 of 1 | 1 of 1 | 0 of 0 |" in table
    assert "- laptop-menu on auto: rate_limit" in table
    assert "At the 12 calls a job took so far: about 804." in left(ALL, [cut, ended], (), 1)


async def test_a_job_the_limit_reached_is_never_a_result_even_when_it_went_on(
    store: Store, tmp_path: Path
) -> None:
    """Auto goes back to its usual model when Terra is at its limit: not what the job is for."""
    load = ToolCall(id="c1", name="load_tools", arguments_json='{"toolboxes": ["computer"]}')
    script = [Message.assistant(tool_calls=(load,)), Message.assistant("527,040 minutes.")]

    class Next(ScriptedBrain):
        async def chat(self, *args: Any, **kw: Any) -> Any:
            if self.model == "gpt-6.1-terra":
                msg = "the plan's limit"
                raise RateLimitError(msg, provider="openai", model=self.model)
            self._script.append(script.pop(0))
            return await super().chat(*args, **kw)

    desktops = make_desktops(FakeDesktop(postbox()))
    async with httpx2.AsyncClient() as http:
        rig = Rig(
            load_config(),
            lambda c: Next([], provider="openai", model=c.model),
            lambda c: c.provider_name == "openai",
            store,
            standard_tools(http, lambda: None),
            ImageStore(tmp_path / "images"),
            http,
            desktops,
        )
        row = Row("question", AUTO, 1, "abc")
        try:
            await run_job(rig, JOBS["question"], AUTO, row)
        finally:
            await desktops.close_all()
    assert (row.stop, row.limited, row.status) == ("final_answer", True, "BROKE")


def test_the_right_answers_in_the_made_up_mail_and_reports_stand_in_them() -> None:
    """Each trap is there: a bill corrected later, one paid already, one due another month."""
    inbox = "\n".join(m.text for m in INBOX)
    assert all(word in inbox for word in ("$142.60", "$131.10", "$65.00", "February 2"))
    assert sum(BILLS_DUE.values()) == 32_020
    assert max(PUMPS, key=lambda n: PUMPS[n]) == "site-07"
    assert (PUMPS["site-07"], sum(PUMPS.values())) == (179, 1_415)
    assert sum(map(len, REPORTS.values())) > 100_000


async def test_what_the_helpers_use_counts_and_the_mailbox_works(
    store: Store, tmp_path: Path
) -> None:
    def tools(*made: tuple[str, str]) -> Message:
        return Message.assistant(
            tool_calls=tuple(
                ToolCall(id=f"{n}{i}", name=n, arguments_json=a) for i, (n, a) in enumerate(made)
            )
        )

    scripts = {
        "gpt-6.2-sol": [
            tools(("have_read", '{"title":"Bills","source":"mail","task":"List every bill due."}')),
            Message.assistant(GOOD["mail-many"][1]),
        ],
        "gpt-6-luna": [
            tools(("gmail_search_threads", "{}")),
            tools(("gmail_get_thread", '{"threadId":"b20"}')),
            Message.assistant("Lake Insurance 131.10 by January 20."),
        ],
    }

    class Next(ScriptedBrain):
        async def chat(self, *args: Any, **kw: Any) -> Any:
            self._script.append(scripts[self.model].pop(0))
            return await super().chat(*args, **kw)

    async with httpx2.AsyncClient() as http:
        rig = Rig(
            load_config(),
            lambda c: Next([], provider="openai", model=c.model),
            gpt,
            store,
            standard_tools(http, lambda: None),
            ImageStore(tmp_path / "images"),
            http,
        )
        row = Row("mail-many", AUTO, 1, "abc")
        await run_job(rig, JOBS["mail-many"], AUTO, row)
    assert (row.status, row.problem) == ("PASSED", "")
    assert (row.helpers, row.models) == (1, {"gpt-6.2-sol": 2, "gpt-6-luna": 3})
