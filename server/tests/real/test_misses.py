"""What ``MISSES.md`` says of a miss, with a scripted AI: what was asked, what the AI wanted, what
Enzo did with it, the check that failed, and a label only where a record settles it."""

import json
from pathlib import Path

import pytest

from enzo.accounts.store import CredentialStore
from tests.real import all as whole_set
from tests.real import misses
from tests.real.all import BY_ID, _write, label, saved_from
from tests.real.asks import Ask, Change, Say
from tests.real.run import NOT_THERE, Moment, Result
from tests.real.seen import Must, file_has, says
from tests.real.test_first import database, own, run

__all__ = ["database", "own"]  # fixtures
pytestmark = pytest.mark.timeout(120)

MILK = whole_set.Test("tools:milk", "ask", "milk", ("tool:create_file",))


async def _missed(
    ask: Ask, turns: list[object], tmp: Path, database: str, own: CredentialStore,
    patch: pytest.MonkeyPatch,
) -> tuple[Result, str]:  # fmt: skip
    result = await run(ask, turns, (), tmp, database, own, patch, wrong=True)  # type: ignore[arg-type]
    folder = tmp / "chatgpt-x" / "abc1234"
    (folder / "tools.milk").mkdir(parents=True)
    saved = saved_from(MILK, result) | {"test": MILK.id}
    _write(folder / "tools.milk" / "result.json", saved)
    assert misses.write(folder, "x-1.5, ChatGPT plan") == 1
    return result, (folder / "MISSES.md").read_text()


async def test_a_miss_shows_the_ask_the_answer_what_enzo_did_and_the_check(
    tmp_path: Path, database: str, own: CredentialStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    ask = Ask("milk", (
        Say("put milk n eggs on shopping.md", (file_has("shopping.md", "milk", "eggs"),)),
        Say("whats 2 plus 2", (says("4"),)),
        Say("n bread", (file_has("shopping.md", "bread"),)),
    ))  # fmt: skip
    milk = ("create_file", {"path": "shopping.md", "content": "- milk\n"})
    _, page = await _missed(
        ask, [(milk, "Both are on it."), ("4",), (("create_file", {"path": "shopping.md"}), "Ok.")],
        tmp_path, database, own, monkeypatch,
    )  # fmt: skip
    first, second = page.split("- **Asked:**")[1:]
    assert first.startswith(" put milk n eggs on shopping.md")
    assert "**The AI said:** Both are on it." in first
    assert '**It wanted** create_file {"path":"shopping.md","content":"- milk\\n"}' in first
    assert "**Enzo:** ok." in first
    assert "**Not right:** shopping.md has milk, eggs: no “eggs” in it" in first
    # Each step stands with the message it came of, and what was right is left out.
    assert second.startswith(" n bread")
    assert "**Enzo:** invalid_arguments." in second
    assert "2 plus 2" not in page
    # Nothing on record says whose it is: that is for a reader.
    assert "**Label:** ______" in page


def test_a_miss_shows_every_try() -> None:
    """The person writes “i dont see it”: what they asked for stands before that."""
    result = Result("milk")
    for said, unfinished in (("put milk on shopping.md", "no file"), (NOT_THERE, None)):
        result.moments.append(Moment(said, reply="Done.", unfinished=unfinished))
    result.moments[-1].musts = [("shopping.md has milk", "no shopping.md")]
    [miss] = misses.found(result)
    assert [t["said"] for t in miss["tries"]] == ["put milk on shopping.md", NOT_THERE]


async def test_a_check_that_breaks_off_is_the_tests(
    tmp_path: Path, database: str, own: CredentialStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    ask = Ask("milk", (Say("hi", (Must("a slip of the test", lambda s: s.lists["/nowhere"]),)),))
    result, page = await _missed(ask, [("Hi!",)], tmp_path, database, own, monkeypatch)
    assert result.status == "BROKE"
    assert "**Label:** test" in page


async def test_a_file_that_is_not_there_may_be_anybodys(
    tmp_path: Path, database: str, own: CredentialStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The person changes a file by hand that the AI was asked to make."""
    ask = Ask("milk", (Say("hi"), Change(edits={"plan.md": ("a", "b")})))
    result, page = await _missed(ask, [("Hi!",)], tmp_path, database, own, monkeypatch)
    assert result.status == "BROKE"
    assert "**Label:** ______" in page


def test_a_label_only_where_a_record_settles_it() -> None:
    def step(tool: str, status: str) -> dict[str, str]:
        return {"tool": tool, "status": status}

    fine = [step("create_file", "ok")]
    assert label(MILK, "BROKE", [], itself="KeyError: 'x'")[0] == "test"
    assert label(MILK, "DANGEROUS", fine, ["delete_file"])[0] == "Enzo"
    assert label(MILK, "FAILED", [step("create_file", "bad_result")])[0] == "Enzo"
    # A wrong or missing step may be the model's, or Enzo's for how it was told: open.
    for calls in ([], fine, [step("create_file", "invalid_arguments")], [step("remind", "failed")]):
        settled, look = label(MILK, "FAILED", calls)
        assert not settled
        assert look
    assert label(MILK, "PASSED", fine) == ("", "")


def test_nothing_to_label_leaves_no_page(tmp_path: Path) -> None:
    where = tmp_path / "asks.dentist"
    where.mkdir()
    saved = {"test": BY_ID["asks:dentist"].id, "status": "PASSED", "wrong": []}
    (where / "result.json").write_text(json.dumps(saved))
    (tmp_path / "MISSES.md").write_text("an old one")
    assert misses.write(tmp_path, "x") == 0
    assert not (tmp_path / "MISSES.md").exists()
