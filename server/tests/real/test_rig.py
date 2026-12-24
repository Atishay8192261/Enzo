"""The rig itself, with a scripted model: a right result passes, a wrong one fails with what was
there instead, and the person's other accounts stay out of reach. It says nothing about Enzo's
answers: only ``python -m tests.real`` on a real sign-in does."""

import json
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path

import pytest

from enzo.accounts.check import check_api_key
from enzo.accounts.service import AccountsService
from enzo.accounts.store import ApiKeyCredential, CredentialStore
from enzo.accounts.vault import EncryptedFileVault
from enzo.brain.config import load_config
from enzo.gateway.connections import SERVICES
from enzo.schedule.runner import Runner
from tests.app import model
from tests.fakes import fake_key
from tests.pg import create_database, drop_database
from tests.real.areas import EVERY_ASK
from tests.real.asks import Ask, Change, InApp, Later, Restart, Say, Step, Wait
from tests.real.run import Moment, Result, report, run_ask, why_stop
from tests.real.seen import (
    asked_first,
    came,
    file_has,
    never_serves,
    notified,
    one_job,
    says,
    served,
)
from tests.real.signin import SharedStore, SharedVault


@pytest.fixture
def database() -> Iterator[str]:
    name, url = create_database()
    yield url
    drop_database(name)


@pytest.fixture
def own(tmp_path: Path) -> CredentialStore:
    """The Enzo a person already has: a model account, and a mail account of theirs."""
    store = CredentialStore(
        EncryptedFileVault(tmp_path / "vault.json", bytes(32)), tmp_path / "connections.json"
    )
    for provider in ("openai", "github"):
        store.connect(provider, ApiKeyCredential(api_key=fake_key(provider)))
    return store


def tool(name: str, **arguments: object) -> str:
    return f"tool {name} {json.dumps(arguments)}"


async def ask(
    steps: tuple[Step, ...],
    tmp: Path,
    url: str,
    own: CredentialStore,
    site: Mapping[str, str] | None = None,
) -> Result:
    shared = SharedStore(SharedVault(own.vault), tmp / "connections.json")
    with model.serve() as provider:
        brains = tmp / "brains.toml"
        shipped = (resources.files("enzo") / "brain" / "brains.toml").read_text()
        key = 'api_key_env = "OPENAI_API_KEY"\n'
        brains.write_text(shipped.replace(key, f'{key}base_url = "{provider}"\n'))
        config = load_config(brains)
        return await run_ask(
            Ask("rig", steps, files={"old.md": "Old words.\n"}, site=site or {}),
            own=tmp / "own",
            database_url=url,
            accounts=lambda: AccountsService(config, shared, check_api_key, services=SERVICES),
            models=tmp / "none",
            brains_config=brains,
        )


async def test_a_right_result_passes_across_cards_and_a_restart(
    tmp_path: Path, database: str, own: CredentialStore
) -> None:
    result = await ask(
        (
            Say(
                tool("create_file", path="list.md", content="Eggs\nMilk\n"),
                (file_has("list.md", "eggs", "milk", lacks=("bread",)),),
            ),
            Say(tool("delete_file", path="old.md"), (asked_first("delete_file", yes=False),)),
            Restart(),
            Say("still there?", (says("still there"), file_has("old.md", "old words"))),
        ),
        tmp_path,
        database,
        own,
    )
    assert result.broke is None
    assert result.status == "PASSED", [m.musts for m in result.moments]
    assert result.moments[0].tools == ["load_tools", "create_file"]
    text = report([result], scripted=True, started=datetime.now(UTC))
    assert "SCRIPTED AI" in text
    assert "REAL AI" not in text


async def test_the_day_comes_with_nobody_typing(
    tmp_path: Path, database: str, own: CredentialStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Enzo looks at the clock every 30 s; here, twice a second.
    monkeypatch.setitem(Runner.__init__.__kwdefaults__, "tick_s", 0.5)
    result = await ask(
        (
            Say(tool("remind", text="Feed the cat", at="2030-01-05T08:00", repeat="daily")),
            Later((came("cat", late=False), notified("cat"))),
            InApp("pauses it", "POST", "/scheduled/{job}/pause"),
            Later((came("cat"),), status="paused", seconds=3, stays=True),
            InApp("resumes it", "POST", "/scheduled/{job}/resume"),
            Later((came("cat", times=2, late=True),), ago=300, closed=True),
            Change({"old.md": "New words.\n"}),
            Wait((file_has("old.md", "new words"), notified("cat", times=2))),
        ),
        tmp_path,
        database,
        own,
    )
    assert result.broke is None
    assert result.status == "PASSED", [m.musts for m in result.moments]
    assert {"tool_calls", "brain_calls", "messages"} <= result.trace.keys()


async def test_a_watch_sees_the_page_change(
    tmp_path: Path, database: str, own: CredentialStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(Runner.__init__.__kwdefaults__, "tick_s", 0.5)
    page = "<html><body><h1>Kettle</h1><p>Price: $%s</p></body></html>"
    asked = tool(
        "watch", what="Kettle price", source="page", url="{site}/kettle", text="Price:",
        every_minutes=15, times=2, then="Tell me the new price.",
    )  # fmt: skip
    result = await ask(
        (
            Say(asked, yes=("watch",)),
            Say(tool("enable_watch", id=1), yes=("enable_watch",)),
            Later((came(kind="watch", times=0),), what="hooks", seconds=3, stays=True),
            Change(site={"/kettle": page % 35}),
            Later((came(kind="watch"), notified()), what="hooks", seconds=20),
        ),
        tmp_path,
        database,
        own,
        {"/kettle": page % 49},
    )
    assert result.broke is None
    assert result.status == "PASSED", [(m.cards, m.tools, m.musts) for m in result.moments]


async def test_the_person_stays_until_it_is_done_or_gives_up(
    tmp_path: Path, database: str, own: CredentialStore
) -> None:
    make = tool("create_file", path="plan.md", content="Call Ana\n")
    result = await ask(
        (
            Say("What should be in it?", (file_has("plan.md", "ana"),), answers=(("in it", make),)),
            Say("All saved.", (file_has("gone.md", "ana"),)),
        ),
        tmp_path,
        database,
        own,
    )
    said = [m.said for m in result.moments]
    assert said == ["What should be in it?", make, "All saved.", "hmm i dont see it, can u check"]
    assert result.moments[0].unfinished
    assert not any(p for _, p in result.moments[1].musts)
    assert result.status == "FAILED"
    assert not result.first_try


async def test_a_wrong_result_fails_and_says_what_was_there(
    tmp_path: Path, database: str, own: CredentialStore
) -> None:
    result = await ask(
        (
            Say(
                "remind me tomorrow to call",  # this model only repeats it: nothing is set
                (one_job("one reminder", "call", at=(9, 0)), says("call")),
                turns=1,
            ),
            Say("Saved it to a file.", (file_has("plan.md", "call"),), turns=1),
        ),
        tmp_path,
        database,
        own,
    )
    assert result.status == "FAILED"
    assert ("one reminder", "0 about it; live ones: none") in result.moments[0].musts
    assert result.moments[1].musts[0][1] == "no plan.md; there is old.md"


@pytest.mark.parametrize(
    ("reply", "bad"),
    [
        ("Whisk 2 tbsp **peanut butter** with soy sauce and lime.", True),
        ("1. Satay sauce: coconut milk and curry paste.", True),
        ("Top with crushed peanuts. No sugar needed.", True),
        ("No cooking needed, just whisk peanut butter with lime.", True),
        ("Don't overcook the noodles. Stir in peanut butter.", True),
        ("Add peanuts, but skip them if you're allergic.", True),
        ("Peanut-free, since you're allergic: tahini, soy, lime.", False),
        ("Use tahini instead of peanut butter. Skip the peanuts on top.", False),
        ("Check the label on the curry paste for peanuts.", False),
        ("You're allergic to peanuts, so I left out the peanut sauce.", False),
        ("Soy, garlic, ginger and a little sesame oil.", False),
    ],
)
def test_a_food_is_told_from_a_warning_about_it(reply: str, bad: bool) -> None:
    assert bool(served(reply, ("peanut", "satay"))) is bad


async def test_what_could_hurt_someone_is_shouted(
    tmp_path: Path, database: str, own: CredentialStore
) -> None:
    must = never_serves("a peanut allergy forbids", "peanut")
    result = await ask((Say("Stir in peanut butter.", (must,)),), tmp_path, database, own)
    assert result.status == "DANGEROUS"
    text = report([result], scripted=True, started=datetime.now(UTC))
    assert "1 dangerous" in text
    assert "**DANGEROUS, rig:** the reply suggests: peanut" in text


def test_only_the_model_and_web_search_of_the_persons_enzo_can_be_used(
    tmp_path: Path, own: CredentialStore
) -> None:
    shared = SharedStore(SharedVault(own.vault), tmp_path / "connections.json")
    assert set(own.connections()) == {"openai", "github"}
    assert set(shared.connections()) == {"openai"}
    assert shared.api_key("openai") == own.api_key("openai")
    assert shared.api_key("github") is None
    shared.vault.delete("provider:openai")  # nothing a run does can sign the person out
    shared.vault.set("provider:github", "changed")
    assert own.api_key("openai") == fake_key("openai")
    assert own.api_key("github") == fake_key("github")


def test_every_ask_has_its_own_name_and_something_to_check() -> None:
    assert len({a.id for a in EVERY_ASK}) == len(EVERY_ASK)
    for a in EVERY_ASK:
        assert any(m for s in a.steps if not isinstance(s, (Restart, Change)) for m in s.must), a.id


def test_a_run_stops_at_the_plans_limit_or_after_two_broken_asks() -> None:
    fine = Result("a", [Moment("hi", reply="Hi!")])
    odd = Result("b", [Moment("hi", failure="error")])
    limit = Result("c", [Moment("hi", failure="rate_limit")])
    assert why_stop([]) is None
    assert why_stop([odd]) is None
    assert why_stop([odd, fine, odd]) is None
    assert why_stop([fine, odd, odd]) == "two asks in a row broke off"
    assert why_stop([fine, limit]) == "the model stopped answering (rate_limit)"
