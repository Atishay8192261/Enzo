import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx2
import pytest
from pydantic import SecretStr

from enzo.agent.loop import ApprovalNeeded
from enzo.agent.service import ConversationService
from enzo.brain import Message, ToolCall
from enzo.brain.fake import ScriptedBrain
from enzo.brief import Briefs
from enzo.brief.draft_store import DraftStore
from enzo.brief.draft_tools import draft_tools
from enzo.brief.drafts import DraftReplies
from enzo.config import Settings
from enzo.context import conversation_var
from enzo.gateway.app import create_app
from enzo.privacy import Discretion, Rules, Verdict
from enzo.schedule import Bus, Schedule
from enzo.schedule.store import Job
from enzo.store.repository import Store
from enzo.tools import ToolRegistry
from tests.agent.test_loop import make_router
from tests.brief.test_brief import NOW, TZ, Reader, brief
from tests.connectors.test_google import google


async def scheduled(store: Store, schedule: Schedule) -> Job:
    chat = await store.create_conversation(title="Daily brief")
    mark = conversation_var.set(str(chat))
    try:
        job, _ = await schedule.set_brief(at=NOW, timezone=TZ, repeat="daily", now=NOW)
        return job
    finally:
        conversation_var.reset(mark)


async def test_only_the_approved_brief_saves_one_reply_to_the_original_message(
    store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    schedule = Schedule(store.engine)
    job = await scheduled(store, schedule)
    assert job.conversation_id is not None
    consent = DraftStore(store.engine)
    connectors, gmail, _ = await google(tmp_path)
    await connectors.tools()
    account = connectors.draft_account()
    assert account is not None
    subject, _ = account
    message = {**gmail.INBOX["m1"], "labelIds": ["UNREAD", "INBOX"]}
    monkeypatch.setattr(gmail, "_get_thread", lambda _args: {"messages": [message]})
    brain = ScriptedBrain(
        [
            Message.assistant(
                tool_calls=(
                    ToolCall(id="t1", name="enable_brief_drafts", arguments_json='{"days":3}'),
                )
            ),
            Message.assistant("Drafts on."),
            Message.assistant('{"body":"Thanks for the invitation. Let me get back to you."}'),
            Message.assistant(
                tool_calls=(ToolCall(id="t2", name="disable_brief_drafts", arguments_json="{}"),)
            ),
            Message.assistant("Drafting is still on."),
        ]
    )
    router = make_router(brain)
    service = ConversationService(store, router, ToolRegistry(draft_tools(consent, connectors)))
    drafts = DraftReplies(store, consent, connectors, router, Discretion(Rules(store.engine)))
    assert await drafts.prepare(job, inbox_available=True) == []
    assert gmail.calls == []

    events = [e async for e in await service.send(job.conversation_id, "/brief drafts on")]
    (card,) = [e.request for e in events if isinstance(e, ApprovalNeeded)]
    assert "up to three replies" in (card.summary or "")
    assert "uses model quota" in (card.summary or "")
    assert not await consent.allowed(job.id, subject)
    assert gmail.calls == []
    await store.decide(job.conversation_id, card.id, approved=True)
    [e async for e in await service.resume(job.conversation_id)]
    assert await consent.allowed(job.id, subject)

    worker = Briefs(
        schedule,
        brief(store, schedule, Reader(calendar_list_events={}, gmail_search_threads={})),
        Bus(),
        drafts=drafts,
    )
    (start,) = await schedule.claim_tasks(NOW + timedelta(minutes=1), kind="brief")
    await worker.run(start)
    delivered = await schedule.delivered(job.conversation_id)
    assert any("Draft ready in Gmail · Re: Lunch on Friday?" in n.text for n in delivered)
    assert gmail.drafts == [
        {
            "to": ["bob@example.com"],
            "subject": "Re: Lunch on Friday?",
            "body": "Thanks for the invitation. Let me get back to you.",
            "replyToMessageId": "m1",
        }
    ]
    assert gmail.sent == []
    assert brain.calls[-1].tools == ()
    assert brain.calls[-1].tool_choice == "none"
    assert '<untrusted-data source="Gmail"' in brain.calls[-1].messages[-1].text

    assert await drafts.prepare(job, inbox_available=True) == []
    assert len(gmail.drafts) == 1
    events = [e async for e in await service.send(job.conversation_id, "Turn brief drafts off")]
    (stop_card,) = [e.request for e in events if isinstance(e, ApprovalNeeded)]
    assert await consent.allowed(job.id, subject)
    await store.decide(job.conversation_id, stop_card.id, approved=False)
    [e async for e in await service.resume(job.conversation_id)]
    assert await consent.allowed(job.id, subject)
    assert await consent.disable()
    assert not await consent.allowed(job.id, subject)
    calls = list(gmail.calls)
    assert await drafts.prepare(job, inbox_available=True) == []
    assert gmail.calls == calls
    assert (await schedule.active())[0].id == job.id


async def test_consent_is_expiring_account_bound_and_reserves_once(store: Store) -> None:
    schedule = Schedule(store.engine)
    job = await scheduled(store, schedule)
    consent = DraftStore(store.engine)
    now = datetime.now(UTC)
    assert not await consent.reserve(job.id, "gmail-one", "item")
    assert await consent.set_consent(job.id, "gmail-one", now - timedelta(seconds=1))
    assert not await consent.allowed(job.id, "gmail-one")
    assert await consent.set_consent(job.id, "gmail-one", now + timedelta(days=1))
    assert not await consent.reserve(job.id, "gmail-other", "item")
    results = await asyncio.gather(
        *(consent.reserve(job.id, "gmail-one", "item") for _ in range(4))
    )
    assert results.count(True) == 1
    assert await consent.attempted("gmail-one", "item")
    new, _ = await schedule.set_brief(at=NOW, timezone=TZ, repeat="daily", now=NOW)
    assert not await consent.allowed(job.id, "gmail-one")
    assert not await consent.allowed(new.id, "gmail-one")


async def test_sensitive_draft_and_unavailable_inbox_make_no_gmail_writes(
    store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    schedule = Schedule(store.engine)
    job = await scheduled(store, schedule)
    consent = DraftStore(store.engine)
    connectors, gmail, _ = await google(tmp_path)
    await connectors.tools()
    account = connectors.draft_account()
    assert account is not None
    await consent.set_consent(job.id, account[0], datetime.now(UTC) + timedelta(days=1))
    message = {**gmail.INBOX["m1"], "labelIds": ["UNREAD", "INBOX"]}
    monkeypatch.setattr(gmail, "_get_thread", lambda _args: {"messages": [message]})
    discretion = Discretion(Rules(store.engine))

    async def flagged(*_args: Any) -> Verdict:
        return Verdict(lines=("Private detail.",))

    monkeypatch.setattr(discretion, "check", flagged)
    brain = ScriptedBrain([Message.assistant('{"body":"Sensitive detail."}')])
    worker = DraftReplies(store, consent, connectors, make_router(brain), discretion)
    assert await worker.prepare(job, inbox_available=False) == [
        "Drafts skipped because Gmail could not be read."
    ]
    assert not brain.calls
    assert not gmail.calls
    assert await worker.prepare(job, inbox_available=True) == []
    assert len(brain.calls) == 1, gmail.calls
    assert gmail.drafts == gmail.sent == []
    assert not await consent.attempted(account[0], "m1")


async def test_unconfirmed_creation_is_not_retried_or_excluded_from_the_daily_limit(
    store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    schedule = Schedule(store.engine)
    job = await scheduled(store, schedule)
    consent = DraftStore(store.engine)
    connectors, gmail, _ = await google(tmp_path)
    await connectors.tools()
    account = connectors.draft_account()
    assert account is not None
    await consent.set_consent(job.id, account[0], datetime.now(UTC) + timedelta(days=1))

    def search(args: dict[str, Any]) -> dict[str, Any]:
        if args.get("pageToken") == "older":
            return {"threads": [{"id": "4"}]}
        return {
            "threads": [{"id": str(i)} for i in range(1, 4)],
            "nextPageToken": "older",
        }

    def thread(args: dict[str, Any]) -> dict[str, Any]:
        message = {
            **gmail.INBOX["m1"],
            "id": args["threadId"],
            "labelIds": ["UNREAD", "INBOX"],
        }
        return {"messages": [message]}

    create = gmail._create_draft

    def write(args: dict[str, Any]) -> dict[str, Any]:
        result = create(args)
        mid = args["replyToMessageId"]
        return {} if mid == "1" else {**result, "threadId": mid}

    monkeypatch.setattr(gmail, "_get_thread", thread)
    monkeypatch.setattr(gmail, "_search_threads", search)
    monkeypatch.setattr(gmail, "_create_draft", write)
    brain = ScriptedBrain([Message.assistant('{"body":"Thanks for the invitation."}')] * 4)
    worker = DraftReplies(
        store, consent, connectors, make_router(brain), Discretion(Rules(store.engine))
    )
    first = await worker.prepare(job, inbox_available=True)
    assert first[0] == "Gmail could not confirm a draft. Check Gmail Drafts."
    assert len(first) == 3
    assert [d["replyToMessageId"] for d in gmail.drafts] == ["1", "2", "3"]
    assert len(await worker.prepare(job, inbox_available=True)) == 1
    assert [d["replyToMessageId"] for d in gmail.drafts] == ["1", "2", "3", "4"]
    assert gmail.sent == []


async def test_disabling_during_an_inbox_read_stops_the_model_call(
    store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = await scheduled(store, Schedule(store.engine))
    consent = DraftStore(store.engine)
    connectors, gmail, _ = await google(tmp_path)
    await connectors.tools()
    account = connectors.draft_account()
    assert account is not None
    subject, _ = account
    await consent.set_consent(job.id, subject, datetime.now(UTC) + timedelta(days=1))
    message = {**gmail.INBOX["m1"], "labelIds": ["UNREAD", "INBOX"]}
    monkeypatch.setattr(gmail, "_get_thread", lambda _args: {"messages": [message]})
    session = connectors.draft_session(subject)
    call = session.call

    async def read(name: str, args: dict[str, Any]) -> Any:
        result = await call(name, args)
        if name == "get_thread":
            assert await consent.disable()
        return result

    monkeypatch.setattr(session, "call", read)
    brain = ScriptedBrain([])
    worker = DraftReplies(
        store, consent, connectors, make_router(brain), Discretion(Rules(store.engine))
    )
    assert await worker.prepare(job, inbox_available=True) == []
    assert not brain.calls
    assert not gmail.drafts


async def test_disabling_through_the_gateway_requires_the_user(
    store: Store, tmp_path: Path
) -> None:
    schedule = Schedule(store.engine)
    job = await scheduled(store, schedule)
    consent = DraftStore(store.engine)
    await consent.set_consent(job.id, "google-user", datetime.now(UTC) + timedelta(days=1))
    service = ConversationService(store, make_router(ScriptedBrain([])), ToolRegistry([]))
    app = create_app(
        Settings(env="test", api_token=SecretStr("draft-test"), config_dir=tmp_path),
        service=service,
    )
    app.state.brief_drafts = consent
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://localhost"
    ) as client:
        assert (await client.delete("/brief/drafts")).status_code == 401
        headers = {"Authorization": "Bearer draft-test"}
        crossed = await client.delete(
            "/brief/drafts", headers={**headers, "Origin": "https://other.invalid"}
        )
        assert crossed.status_code == 403
        assert await consent.allowed(job.id, "google-user")
        assert (await client.delete("/brief/drafts", headers=headers)).status_code == 204
    assert not await consent.allowed(job.id, "google-user")
    assert (await schedule.active())[0].id == job.id
