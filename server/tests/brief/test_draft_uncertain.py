import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from enzo.brief.drafts import DRAFTS_FILE, DraftRefusedError, DraftReplies, Target, finisher
from enzo.workflows.store import Run


async def test_uncertain_attempts_are_persisted_and_counted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime.now(UTC)
    drafts = DraftReplies(tmp_path, lambda name: None, clock=lambda: now)
    drafts.set(True)
    calls: list[str] = []

    async def target(message_id: str) -> Target:
        return Target(message_id, "to@example.com", "Re: hello")

    async def timeout(name: str, **kwargs: object) -> dict[str, Any]:
        assert name == "gmail_create_draft"
        calls.append(str(kwargs["replyToMessageId"]))
        state = json.loads((tmp_path / DRAFTS_FILE).read_text())
        assert state["drafted"][-1]["confirmed"] is False
        raise TimeoutError

    monkeypatch.setattr(drafts, "target", target)
    monkeypatch.setattr(drafts, "_call", timeout)
    for i in range(1, 4):
        with pytest.raises(DraftRefusedError, match="did not confirm"):
            await drafts.save(f"m{i}", "Hello")
    assert drafts.drafted(now - timedelta(seconds=1)) == []
    restarted = DraftReplies(tmp_path, lambda name: None, clock=lambda: now)
    monkeypatch.setattr(restarted, "target", target)
    monkeypatch.setattr(restarted, "_call", timeout)
    with pytest.raises(DraftRefusedError, match="won't draft it again for 3 days"):
        await restarted.save("m1", "Hello")
    # Unconfirmed drafts don't count toward the day's cap: another email is still tried.
    with pytest.raises(DraftRefusedError, match="did not confirm"):
        await restarted.save("m4", "Hello")
    assert calls == ["m1", "m2", "m3", "m4"]


async def test_an_unconfirmed_email_is_tried_again_after_3_days(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime.now(UTC)
    clock = [now]
    drafts = DraftReplies(tmp_path, lambda name: None, clock=lambda: clock[0])
    drafts.set(True)
    calls: list[str] = []

    async def target(message_id: str) -> Target:
        return Target(message_id, "to@example.com", "Re: hello")

    async def gmail(name: str, **kwargs: object) -> dict[str, Any]:
        calls.append(str(kwargs["replyToMessageId"]))
        if len(calls) == 1:
            raise TimeoutError
        return {"id": f"d{len(calls)}"}

    monkeypatch.setattr(drafts, "target", target)
    monkeypatch.setattr(drafts, "_call", gmail)
    with pytest.raises(DraftRefusedError, match="did not confirm"):
        await drafts.save("m1", "Hello")
    clock[0] = now + timedelta(days=2, hours=23)
    with pytest.raises(DraftRefusedError, match="won't draft it again for 3 days"):
        await drafts.save("m1", "Hello")
    clock[0] = now + timedelta(days=3, minutes=1)
    await drafts.save("m1", "Hello")
    assert calls == ["m1", "m1"]
    assert [d.message_id for d in drafts.drafted(now)] == ["m1"]


async def test_five_unconfirmed_drafts_in_a_day_stop_drafting_until_it_clears(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Gmail saving drafts but never confirming them must not mean unlimited drafts."""
    now = datetime.now(UTC)
    clock = [now]
    drafts = DraftReplies(tmp_path, lambda name: None, clock=lambda: clock[0])
    drafts.set(True)
    calls: list[str] = []

    async def target(message_id: str) -> Target:
        return Target(message_id, "to@example.com", "Re: hello")

    async def unconfirmed(name: str, **kwargs: object) -> dict[str, Any]:
        calls.append(str(kwargs["replyToMessageId"]))
        return {}  # saved, perhaps, but no draft ID back

    monkeypatch.setattr(drafts, "target", target)
    monkeypatch.setattr(drafts, "_call", unconfirmed)
    for i in range(1, 6):
        with pytest.raises(DraftRefusedError, match="did not confirm"):
            await drafts.save(f"m{i}", "Hello")
    stopped = "5 reply drafts in the last day, so Enzo stopped drafting"
    with pytest.raises(DraftRefusedError, match=stopped):
        await drafts.save("m6", "Hello")
    assert calls == ["m1", "m2", "m3", "m4", "m5"]
    clock[0] = now + timedelta(days=1, minutes=1)
    with pytest.raises(DraftRefusedError, match="did not confirm a reply draft for this email"):
        await drafts.save("m6", "Hello")
    assert calls[-1] == "m6"


async def test_three_confirmed_drafts_still_stop_the_day(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime.now(UTC)
    drafts = DraftReplies(tmp_path, lambda name: None, clock=lambda: now)
    drafts.set(True)

    async def target(message_id: str) -> Target:
        return Target(message_id, "to@example.com", "Re: hello")

    async def gmail(name: str, **kwargs: object) -> dict[str, Any]:
        return {"id": f"d-{kwargs['replyToMessageId']}"}

    monkeypatch.setattr(drafts, "target", target)
    monkeypatch.setattr(drafts, "_call", gmail)
    for i in range(1, 4):
        await drafts.save(f"m{i}", "Hello")
    with pytest.raises(DraftRefusedError, match="no more until tomorrow"):
        await drafts.save("m4", "Hello")


async def test_legacy_and_confirmed_records_are_visible(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime.now(UTC)
    state = {
        "drafts": True,
        "drafted": [{"id": "old", "at": now.isoformat(), "to": "a@example.com", "subject": "Hi"}],
    }
    (tmp_path / DRAFTS_FILE).write_text(json.dumps(state))
    drafts = DraftReplies(tmp_path, lambda name: None, clock=lambda: now)

    async def target(message_id: str) -> Target:
        return Target(message_id, "b@example.com", "Re: hello")

    async def create(name: str, **kwargs: object) -> dict[str, Any]:
        assert name == "gmail_create_draft"
        return {"id": "remote"}

    monkeypatch.setattr(drafts, "target", target)
    monkeypatch.setattr(drafts, "_call", create)
    saved = await drafts.save("new", "Hello")
    assert saved.confirmed is True
    visible = drafts.drafted(now - timedelta(seconds=1))
    assert [d.message_id for d in visible] == ["old", "new"]
    assert all(d.confirmed for d in visible)
    state = json.loads((tmp_path / DRAFTS_FILE).read_text())
    assert state["drafted"][-1]["confirmed"] is True


async def test_cancellation_leaves_a_pending_attempt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime.now(UTC)
    drafts = DraftReplies(tmp_path, lambda name: None, clock=lambda: now)
    drafts.set(True)

    async def target(message_id: str) -> Target:
        return Target(message_id, "a@example.com", "Re: hello")

    async def cancel(name: str, **kwargs: object) -> dict[str, Any]:
        raise asyncio.CancelledError

    monkeypatch.setattr(drafts, "target", target)
    monkeypatch.setattr(drafts, "_call", cancel)
    with pytest.raises(asyncio.CancelledError):
        await drafts.save("m1", "Hello")
    assert drafts.drafted(now - timedelta(seconds=1)) == []
    restarted = DraftReplies(tmp_path, lambda name: None, clock=lambda: now)
    with pytest.raises(DraftRefusedError, match="won't draft it again for 3 days"):
        await restarted.save("m1", "Hello")


async def test_storage_failure_prevents_remote_create(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    drafts = DraftReplies(tmp_path, lambda name: None)
    drafts.set(True)
    calls: list[str] = []

    async def target(message_id: str) -> Target:
        return Target(message_id, "a@example.com", "Re: hello")

    async def create(name: str, **kwargs: object) -> dict[str, Any]:
        calls.append(name)
        return {"id": "remote"}

    def fail_write(*args: object) -> None:
        raise OSError("disk failed")

    monkeypatch.setattr(drafts, "target", target)
    monkeypatch.setattr(drafts, "_call", create)
    monkeypatch.setattr(drafts, "_write", fail_write)
    with pytest.raises(OSError, match="disk failed"):
        await drafts.save("m1", "Hello")
    assert calls == []


async def test_record_failure_after_create_stays_pending(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime.now(UTC)
    drafts = DraftReplies(tmp_path, lambda name: None, clock=lambda: now)
    drafts.set(True)
    original_write = drafts._write
    calls: list[str] = []

    async def target(message_id: str) -> Target:
        return Target(message_id, "a@example.com", "Re: hello")

    async def create(name: str, **kwargs: object) -> dict[str, Any]:
        calls.append(name)
        return {"id": "remote"}

    def fail_confirmation(on: bool, made: Any) -> None:
        if any(d.confirmed for d in made):
            raise OSError("disk failed")
        original_write(on, made)

    monkeypatch.setattr(drafts, "target", target)
    monkeypatch.setattr(drafts, "_call", create)
    monkeypatch.setattr(drafts, "_write", fail_confirmation)
    with pytest.raises(DraftRefusedError, match="could not record it"):
        await drafts.save("m1", "Hello")
    assert calls == ["gmail_create_draft"]
    assert drafts.drafted(now - timedelta(seconds=1)) == []
    restarted = DraftReplies(tmp_path, lambda name: None, clock=lambda: now)
    with pytest.raises(DraftRefusedError, match="won't draft it again for 3 days"):
        await restarted.save("m1", "Hello")


@pytest.mark.parametrize("payload", [{}, {"id": ""}, {"id": 1}])
async def test_missing_draft_id_is_uncertain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, payload: dict[str, Any]
) -> None:
    now = datetime.now(UTC)
    drafts = DraftReplies(tmp_path, lambda name: None, clock=lambda: now)
    drafts.set(True)

    async def target(message_id: str) -> Target:
        return Target(message_id, "a@example.com", "Re: hello")

    async def create(name: str, **kwargs: object) -> dict[str, Any]:
        return payload

    monkeypatch.setattr(drafts, "target", target)
    monkeypatch.setattr(drafts, "_call", create)
    with pytest.raises(DraftRefusedError, match="did not confirm"):
        await drafts.save("m1", "Hello")
    assert drafts.drafted(now - timedelta(seconds=1)) == []
    restarted = DraftReplies(tmp_path, lambda name: None, clock=lambda: now)
    with pytest.raises(DraftRefusedError, match="won't draft it again for 3 days"):
        await restarted.save("m1", "Hello")


async def test_finisher_reports_uncertain_attempts(tmp_path: Path) -> None:

    now = datetime.now(UTC)
    drafts = DraftReplies(tmp_path, lambda name: None, clock=lambda: now)
    run = cast(Run, SimpleNamespace(created_at=now - timedelta(seconds=1)))
    state = {
        "drafts": True,
        "drafted": [
            {
                "id": "m1",
                "at": now.isoformat(),
                "to": "a@example.com",
                "subject": "One",
                "confirmed": False,
            },
        ],
    }
    (tmp_path / DRAFTS_FILE).write_text(json.dumps(state))
    result = await finisher(drafts)(run, [], None)
    assert result is not None
    assert "did not confirm one reply draft" in result
    assert "Gmail did not confirm one reply draft: check Gmail Drafts" in result
    assert "won't draft that email again for 3 days" in result
    assert "No email needed" not in result
    mixed = {
        "drafts": True,
        "drafted": [
            {
                "id": "m1",
                "at": now.isoformat(),
                "to": "a@example.com",
                "subject": "One",
                "confirmed": False,
            },
            {
                "id": "m2",
                "at": now.isoformat(),
                "to": "b@example.com",
                "subject": "Two",
                "confirmed": True,
            },
        ],
    }
    (tmp_path / DRAFTS_FILE).write_text(json.dumps(mixed))
    result = await finisher(drafts)(run, [], None)
    assert result is not None
    assert "Draft ready in Gmail: Two (to b@example.com)" in result
    assert "did not confirm one reply draft" in result
    later = cast(Run, SimpleNamespace(created_at=now + timedelta(seconds=1)))
    result = await finisher(drafts)(later, [], None)
    assert result == "No email needed an answer: no reply drafts were saved."
