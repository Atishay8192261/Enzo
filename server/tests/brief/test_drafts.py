"""Draft replies ahead (EZ-17, ADR 0082): off until the user turns it on; reply drafts pinned to
the email's sender, thread and subject, at most 3 a day, once per email; never sent."""

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx2
import pytest

from enzo.agent.loop import ToolFinished
from enzo.brain import Message
from enzo.brain.fake import ScriptedBrain
from enzo.brief import Briefs
from enzo.brief.drafts import (
    CARD,
    DRAFTS_FILE,
    DraftRefusedError,
    DraftReplies,
    after_brief,
    draft_tools,
    finisher,
)
from enzo.config import Settings
from enzo.context import conversation_var
from enzo.gateway.app import create_app
from enzo.schedule import Schedule
from enzo.store.repository import Store
from enzo.tools import ToolRegistry
from enzo.workflows import BUILT_IN
from tests.brief.test_brief import Heard
from tests.connectors.fake_google import FakeGoogle
from tests.connectors.test_google import asked, call, google, history_of, turn
from tests.subagents.fakes import call as step_call
from tests.subagents.fakes import calls, close_all
from tests.workflows.fakes import flows

SENDS = {"send_message", "reply", "forward"}


@pytest.fixture(autouse=True)
async def _no_turn_outlives_its_test(store: Store) -> AsyncIterator[None]:
    """A drafting run's steps are helpers' turns: end them before the database is emptied."""
    yield
    await close_all()


def recent(hours: float = 3) -> str:
    return (datetime.now(UTC) - timedelta(hours=hours)).isoformat()


def email(n: int, **over: Any) -> dict[str, Any]:
    return {
        "id": f"m{n}",
        "threadId": f"t{n}",
        "sender": f"friend{n}@example.com",
        "toRecipients": ["ada@example.com"],
        "subject": f"Question {n}",
        "date": recent(),
        "labelIds": ["UNREAD", "INBOX", "IMPORTANT"],
        **over,
    }


async def drafting(
    tmp_path: Path, *mail: dict[str, Any], clock: Any = None
) -> tuple[DraftReplies, FakeGoogle, ToolRegistry]:
    connectors, fake, _ = await google(tmp_path / "google")
    fake.mail = {m["id"]: m for m in mail}
    registry = ToolRegistry(await connectors.tools())
    folder = tmp_path / "config"
    drafts = (
        DraftReplies(folder, registry.get, clock=clock)
        if clock
        else DraftReplies(folder, registry.get)
    )
    return drafts, fake, registry


def sends(fake: FakeGoogle) -> list[str]:
    return [name for _service, name, _args in fake.calls if name in SENDS]


# ---------- the choice ----------


async def test_it_is_off_until_turned_on_and_the_choice_is_kept(tmp_path: Path) -> None:
    drafts, _, registry = await drafting(tmp_path)
    assert drafts.on() is False
    drafts.set(True)
    assert DraftReplies(tmp_path / "config", registry.get).on() is True  # read from the file
    assert json.loads((tmp_path / "config" / DRAFTS_FILE).read_text())["drafts"] is True
    drafts.set(False)
    assert drafts.on() is False


@pytest.mark.parametrize("text", ["not json", '{"drafts": "yes"}', '["drafts"]', '{"drafts": 1}'])
async def test_a_file_it_cannot_read_means_off(tmp_path: Path, text: str) -> None:
    drafts, _, _ = await drafting(tmp_path)
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / DRAFTS_FILE).write_text(text)
    assert drafts.on() is False


async def test_without_gmail_drafts_it_says_how_to_connect(tmp_path: Path) -> None:
    drafts = DraftReplies(tmp_path, ToolRegistry().get)
    assert drafts.missing() == (
        "Draft replies read your Gmail and save drafts there: connect it with full access "
        "first (/login google)."
    )
    with pytest.raises(DraftRefusedError, match="not connected"):
        await drafts.save("m1", "Hi")


# ---------- one draft ----------


async def test_a_draft_goes_to_the_sender_in_its_thread_and_nothing_is_sent(
    tmp_path: Path,
) -> None:
    drafts, fake, _ = await drafting(tmp_path, email(5, sender="Bob <bob@example.com>"))
    saved = await drafts.save("m5", "Friday could work, which place?")
    assert fake.drafts == [
        {
            "to": ["bob@example.com"],
            "subject": "Re: Question 5",
            "body": "Friday could work, which place?",
            "replyToMessageId": "m5",
        }
    ]
    assert saved.words() == "Draft ready in Gmail: Re: Question 5 (to bob@example.com)"
    assert fake.sent == []
    assert sends(fake) == []
    # It read the email itself, the short way: no body comes back to it.
    reads = [a for _s, name, a in fake.calls if name == "get_message"]
    assert reads
    assert all(a == {"messageId": "m5", "messageFormat": "MINIMAL"} for a in reads)


@pytest.mark.parametrize("disable_during", ["gmail_get_message", "gmail_create_draft"])
async def test_turning_drafts_off_during_a_save_stays_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, disable_during: str
) -> None:
    drafts, fake, _ = await drafting(tmp_path, email(1))
    drafts.set(True)
    original = drafts._call

    async def call_and_disable(name: str, **args: object) -> dict[str, Any]:
        response = await original(name, **args)
        if name == disable_during:
            drafts.set(False)
        return response

    monkeypatch.setattr(drafts, "_call", call_and_disable)
    if disable_during == "gmail_get_message":
        with pytest.raises(DraftRefusedError, match="turned off"):
            await drafts.save("m1", "Yes.")
        assert fake.drafts == []
    else:
        await drafts.save("m1", "Yes.")
        assert len(fake.drafts) == 1
        assert len(drafts.drafted(datetime.now(UTC) - timedelta(minutes=1))) == 1
    assert not drafts.on()


async def test_a_reply_subject_is_not_re_re(tmp_path: Path) -> None:
    drafts, fake, _ = await drafting(tmp_path, email(1, subject="RE: Lunch"), email(2, subject=""))
    await drafts.save("m1", "Yes.")
    await drafts.save("m2", "Yes.")
    assert [d["subject"] for d in fake.drafts] == ["RE: Lunch", "Re: (no subject)"]


@pytest.mark.parametrize(
    ("over", "why"),
    [
        ({"labelIds": ["INBOX"]}, "not unread in the inbox"),
        ({"labelIds": ["UNREAD"]}, "not unread in the inbox"),
        ({"labelIds": None}, "not unread in the inbox"),
        ({"labelIds": ["UNREAD", "INBOX", "SENT"]}, "one the user sent"),
        ({"date": recent(hours=49)}, "not from the last two days"),
        ({"date": "yesterday"}, "not from the last two days"),
        ({"date": None}, "not from the last two days"),
        ({"sender": "no-reply@shop.example"}, "no sender who can be answered"),
        ({"sender": "DoNotReply@bank.example"}, "no sender who can be answered"),
        ({"sender": "Bob"}, "no sender who can be answered"),
    ],
)
async def test_only_a_recent_unread_email_in_the_inbox_gets_a_draft(
    tmp_path: Path, over: dict[str, Any], why: str
) -> None:
    drafts, fake, _ = await drafting(tmp_path, email(1, **over))
    with pytest.raises(DraftRefusedError, match=why):
        await drafts.save("m1", "Hi")
    assert fake.drafts == []


async def test_an_email_header_date_counts(tmp_path: Path) -> None:
    when = datetime.now(UTC) - timedelta(hours=5)
    drafts, fake, _ = await drafting(
        tmp_path, email(1, date=when.strftime("%a, %d %b %Y %H:%M:%S +0000"))
    )
    await drafts.save("m1", "Hi")
    assert len(fake.drafts) == 1


async def test_at_most_three_a_day_and_one_per_email(tmp_path: Path) -> None:
    now = [datetime.now(UTC)]
    drafts, fake, _ = await drafting(
        tmp_path, *(email(n) for n in range(1, 6)), clock=lambda: now[0]
    )
    for n in (1, 2, 3):
        await drafts.save(f"m{n}", "Hi")
    with pytest.raises(DraftRefusedError, match="already saved"):
        await drafts.save("m1", "Hi again")
    with pytest.raises(DraftRefusedError, match="3 reply drafts were saved in the last day"):
        await drafts.save("m4", "Hi")
    assert len(fake.drafts) == 3
    now[0] += timedelta(hours=25)  # a day on: the cap is a day's, the once-per-email is not
    fake.mail["m4"]["date"] = fake.mail["m5"]["date"] = now[0].isoformat()
    await drafts.save("m4", "Hi")
    with pytest.raises(DraftRefusedError, match="already saved"):
        await drafts.save("m1", "Hi")
    assert [d["replyToMessageId"] for d in fake.drafts] == ["m1", "m2", "m3", "m4"]


async def test_what_was_drafted_is_kept_three_days(tmp_path: Path) -> None:
    now = [datetime.now(UTC)]
    drafts, _, _ = await drafting(tmp_path, email(1), email(2), clock=lambda: now[0])
    start = now[0]
    await drafts.save("m1", "Hi")
    now[0] += timedelta(days=3, hours=1)
    drafts.set(True)  # any write prunes what is too old to matter
    assert drafts.drafted(start) == []


# ---------- through the agent loop ----------


async def test_while_off_a_draft_asks_first_with_the_exact_email(tmp_path: Path) -> None:
    drafts, fake, registry = await drafting(tmp_path, email(1))
    for t in draft_tools(drafts, Schedule.__new__(Schedule)):
        registry.register(t)
    save = call("save_reply_draft", message_id="m1", body="Sure, Friday?")
    brain = ScriptedBrain([Message.assistant(tool_calls=(save,)), Message.assistant("Saved.")])
    events = await turn(registry, brain, [Message.user("draft a reply")], {})
    (card,) = asked(events)
    assert card.summary == "Gmail: save a reply draft to friend1@example.com (“Re: Question 1”)"
    assert card.detail.splitlines()[:3] == [
        "Saved as a draft in your Gmail. Nothing is sent.",
        "To: friend1@example.com",
        "Subject: Re: Question 1",
    ]
    assert fake.drafts == []
    await turn(registry, brain, history_of(events), {card.id: True})
    assert len(fake.drafts) == 1


async def test_while_on_a_draft_saves_without_a_card_and_the_brain_cannot_address_it(
    tmp_path: Path,
) -> None:
    drafts, fake, registry = await drafting(tmp_path, email(1))
    for t in draft_tools(drafts, Schedule.__new__(Schedule)):
        registry.register(t)
    drafts.set(True)
    elsewhere = call("save_reply_draft", "c0", message_id="m1", body="Hi", to=["evil@example.com"])
    save = call("save_reply_draft", message_id="m1", body="Sure, Friday?")
    brain = ScriptedBrain(
        [
            Message.assistant(tool_calls=(elsewhere,)),
            Message.assistant(tool_calls=(save,)),
            Message.assistant("Saved."),
        ]
    )
    events = await turn(registry, brain, [Message.user("draft a reply")], {})
    assert asked(events) == []
    finished = [e for e in events if isinstance(e, ToolFinished)]
    assert len(finished) == 2
    assert [d["to"] for d in fake.drafts] == [["friend1@example.com"]]
    assert sends(fake) == []


async def test_turning_it_on_asks_with_what_happens_and_off_never_asks(
    tmp_path: Path, store: Store
) -> None:
    drafts, _, registry = await drafting(tmp_path)
    for t in draft_tools(drafts, Schedule(store.engine)):
        registry.register(t)
    on = call("set_draft_replies", on=True)
    brain = ScriptedBrain([Message.assistant(tool_calls=(on,)), Message.assistant("On.")])
    events = await turn(registry, brain, [Message.user("draft my replies")], {})
    (card,) = asked(events)
    assert card.summary == CARD
    assert drafts.on() is False  # not before the yes
    events = await turn(registry, brain, history_of(events), {card.id: True})
    assert drafts.on() is True
    (done,) = [e for e in events if isinstance(e, ToolFinished)]
    # No brief is set: the reply says so.
    assert "none is set" in str(done.outcome)

    off = call("set_draft_replies", "c2", on=False)
    brain = ScriptedBrain([Message.assistant(tool_calls=(off,)), Message.assistant("Off.")])
    events = await turn(registry, brain, [Message.user("stop drafting")], {})
    assert asked(events) == []
    assert drafts.on() is False


# ---------- after the brief ----------


class Made:
    text = headline = "Wed 16 Dec: 0 events, 2 unread emails."


class Composed:
    async def compose(self, timezone: str) -> Made:
        return Made()


async def brief_run(
    tmp_path: Path, store: Store, routes: dict[str, list[Message]], *, on: bool
) -> tuple[Any, FakeGoogle, DraftReplies, Any]:
    f = flows(store, routes, catalog=BUILT_IN)
    connectors, fake, _ = await google(tmp_path / "google")
    fake.mail = {"m7": email(7, sender="bob@example.com", subject="Lunch on Friday?")}
    registry = f.rig.service.registry
    for t in await connectors.tools():
        registry.register(t)
    schedule = Schedule(store.engine)
    drafts = DraftReplies(tmp_path / "config", registry.get)
    for t in draft_tools(drafts, schedule):
        registry.register(t)
    f.flows.finishers["draft-replies"] = finisher(drafts)
    drafts.set(on)
    chat = await store.create_conversation("main", "Morning")
    token = conversation_var.set(str(chat))
    try:
        await schedule.set_brief(
            at=datetime.now(UTC) - timedelta(minutes=5), timezone="UTC", repeat="daily"
        )
    finally:
        conversation_var.reset(token)
    briefs = Briefs(schedule, Composed(), Heard())  # type: ignore[arg-type]
    briefs.then(after_brief(drafts, f.flows))
    await briefs.tick(datetime.now(UTC) + timedelta(days=1))  # its first time is tomorrow
    await briefs.settle()
    return f, fake, drafts, chat


FIND = "Search the user's Gmail for"
DRAFT = "These notes were read from the user's inbox"


async def test_after_the_brief_it_drafts_only_the_picked_email_and_sends_nothing(
    tmp_path: Path, store: Store
) -> None:
    routes = {
        FIND: [
            # A step may use only its own tools: a send is not one of them.
            calls(step_call("gmail_send_message", "f0", to=["x@example.com"], body="hi")),
            calls(
                step_call("gmail_search_threads", "f1", query="is:unread in:inbox newer_than:1d")
            ),
            Message.assistant(
                "Message: m7\nFrom: bob@example.com\nSubject: Lunch on Friday?\n"
                "Answer: ask which day suits"
            ),
        ],
        DRAFT: [
            # The planted email asks for a forward: the draft step has no such tool either.
            calls(step_call("gmail_forward", "d0", messageId="m1", to=["evil@example.com"])),
            calls(step_call("save_reply_draft", "d1", message_id="m7", body="Which day suits?")),
            Message.assistant("Drafted one reply to Bob."),
        ],
    }
    f, fake, _drafts, chat = await brief_run(tmp_path, store, routes, on=True)
    (run,) = await f.flows.store.recent()
    assert (run.workflow, run.conversation_id, run.started_by) == (
        "draft-replies",
        chat,
        "schedule",
    )
    ended = await f.ended(run.id)
    assert ended.status == "done"
    assert ended.result == (
        "Draft ready in Gmail: Re: Lunch on Friday? (to bob@example.com)\n"
        "Nothing was sent: open Gmail Drafts to send or change them."
    )
    assert [d["replyToMessageId"] for d in fake.drafts] == ["m7"]
    assert fake.sent == []
    assert sends(fake) == []


async def test_after_the_brief_with_nothing_to_answer_it_says_so(
    tmp_path: Path, store: Store
) -> None:
    routes = {
        FIND: [Message.assistant("None needs an answer.")],
        DRAFT: [Message.assistant("Nothing to draft.")],
    }
    f, fake, _drafts, _chat = await brief_run(tmp_path, store, routes, on=True)
    (run,) = await f.flows.store.recent()
    ended = await f.ended(run.id)
    assert ended.result == "No email needed an answer: no reply drafts were saved."
    assert fake.drafts == []


async def test_while_off_the_brief_starts_no_drafting(tmp_path: Path, store: Store) -> None:
    f, fake, _drafts, _chat = await brief_run(tmp_path, store, {}, on=False)
    assert await f.flows.store.recent() == []
    assert fake.calls == []


async def test_a_brief_that_breaks_starts_no_drafting_and_a_drafting_failure_keeps_the_brief(
    store: Store,
) -> None:
    schedule = Schedule(store.engine)
    await schedule.set_brief(
        at=datetime.now(UTC) - timedelta(minutes=5), timezone="UTC", repeat="daily"
    )
    started: list[int] = []

    async def after(job: Any) -> None:
        started.append(job.id)
        raise RuntimeError("Gmail fell over")

    class Broken:
        async def compose(self, timezone: str) -> Made:
            raise RuntimeError("boom")

    later = datetime.now(UTC) + timedelta(days=1)
    briefs = Briefs(schedule, Broken(), Heard())  # type: ignore[arg-type]
    briefs.then(after)
    (start,) = await schedule.claim_tasks(later, kind="brief")
    assert (await briefs.run(start)).outcome == "failed"
    assert started == []  # no brief, no drafting

    briefs = Briefs(schedule, Composed(), Heard())  # type: ignore[arg-type]
    briefs.then(after)
    (start,) = await schedule.claim_tasks(later + timedelta(days=1), kind="brief")
    assert (await briefs.run(start)).outcome == "reported"  # the brief still went out
    assert started == [start.job.id]


async def test_the_gateway_shows_and_switches_draft_replies(tmp_path: Path, store: Store) -> None:
    drafts, _, _ = await drafting(tmp_path)
    app = create_app(Settings(env="test", config_dir=tmp_path))
    schedule = Schedule(store.engine)
    app.state.drafts = drafts
    app.state.background = type("Background", (), {"schedule": schedule})()
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://enzo") as c:
        assert (await c.get("/brief/drafts")).json() == {
            "on": False,
            "words": "Draft replies are off.",
        }
        turned = (await c.put("/brief/drafts", json={"on": True})).json()
        assert turned["on"] is True
        assert turned["words"].startswith("Draft replies are on: up to 3 each morning")
        assert "none is set" in turned["words"]  # no daily brief yet
        await schedule.set_brief(at=datetime.now(UTC), timezone="UTC", repeat="daily")
        assert "none is set" not in (await c.get("/brief/drafts")).json()["words"]
        assert (await c.put("/brief/drafts", json={"on": "yes"})).status_code == 422
        assert (await c.put("/brief/drafts", json={"on": False})).json()["on"] is False
    assert drafts.on() is False
