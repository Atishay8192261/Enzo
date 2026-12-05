"""Enzo on Telegram (ADR 0046) end to end: the fake Bot API over HTTP, a real database, a
scripted brain. Pairing, chatting, approvals by button, groups, deliveries, resilience."""

import json
import logging
import uuid
from pathlib import Path

import pytest

from enzo.brain import Message, ToolCall
from enzo.brain.models import ImagePart
from enzo.store.repository import Store
from enzo.telegram import PairingError, TelegramStore
from enzo.telegram.bridge import _key
from tests.agent import tools as t
from tests.images.pictures import photo
from tests.telegram.fake_bot_api import BOT, GROUP, OWNER, STRANGER, private
from tests.telegram.rig import TOKEN, Rig, code_in, paired, rig, settled, until


def email(cid: str, value: str) -> ToolCall:
    return ToolCall(id=cid, name="send_email", arguments_json=json.dumps({"value": value}))


# ---- pairing: only the owner's account ----


async def test_a_code_pairs_the_account_that_asked_and_no_one_else(
    store: Store, tmp_path: Path
) -> None:
    async with rig(store, tmp_path, [Message.assistant("Hi Ana!")]) as r:
        r.fake.says(STRANGER, "/start")
        await settled(r)
        stranger_code = code_in(r.fake.texts(STRANGER["id"])[-1])
        r.fake.says(OWNER, "/start")
        await settled(r)
        owner_code = code_in(r.fake.texts(OWNER["id"])[-1])
        assert r.bridge.status().waiting == ("Eve (@eve)", "Ana (@ana)")

        with pytest.raises(PairingError, match="doesn't match"):
            await r.bridge.pair("000000" if owner_code != "000000" else "111111", None)
        assert not r.bridge.status().paired

        await r.bridge.pair(owner_code, "Europe/Berlin")
        status = r.bridge.status()
        assert (status.paired, status.owner, status.bot) == (True, "Ana (@ana)", "@enzo_test_bot")
        assert status.waiting == ()  # every other code is void now
        assert "Connected to your Enzo" in r.fake.texts(OWNER["id"])[-1]
        with pytest.raises(PairingError):
            await r.bridge.pair(stranger_code, None)  # too late: pairing happened

        r.fake.says(OWNER, "hello")
        await settled(r)
        await until(lambda: "Hi Ana!" in r.fake.texts(OWNER["id"]))
        sent = r.brain.calls[0].messages[-1]
        assert sent.parts[0].text == "hello"  # type: ignore[union-attr]
        context = sent.parts[-1].text  # type: ignore[union-attr]
        assert "device: telegram" in context
        assert "timezone: Europe/Berlin" in context  # from the app the owner paired in


async def test_after_pairing_strangers_are_ignored_and_logged_by_id_only(
    store: Store, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    async with rig(store, tmp_path, []) as r:
        await paired(r)
        before = len(r.fake.calls)
        with caplog.at_level(logging.INFO, logger="enzo.telegram"):
            r.fake.says(STRANGER, "/start")
            r.fake.says(STRANGER, "what does Ana remember?")
            await settled(r)
        assert r.fake.texts(STRANGER["id"])[-1:] != ["anything"]
        sent_after = [c for c in r.fake.calls[before:] if c.method != "getUpdates"]
        assert sent_after == []  # silent: no code, no reply, no turn
        assert r.brain.calls == []
        ignored = [rec for rec in caplog.records if rec.getMessage() == "telegram.ignored"]
        assert [getattr(rec, "sender", None) for rec in ignored] == [999, 999]
        assert "Ana remember" not in caplog.text


async def test_wrong_codes_void_the_waiting_ones(store: Store, tmp_path: Path) -> None:
    async with rig(store, tmp_path) as r:
        r.fake.says(OWNER, "/start")
        await settled(r)
        code = code_in(r.fake.texts(OWNER["id"])[-1])
        wrong = "123456" if code != "123456" else "654321"
        for _ in range(5):
            with pytest.raises(PairingError):
                await r.bridge.pair(wrong, None)
        with pytest.raises(PairingError):
            await r.bridge.pair(code, None)  # guessing in Enzo cannot go on forever


# ---- chatting ----


async def test_a_reply_streams_as_a_draft_then_arrives_formatted(
    store: Store, tmp_path: Path
) -> None:
    reply = "**Done.** Here is the list:\n- one\n- two <b>"
    async with rig(store, tmp_path, [Message.assistant(reply)]) as r:
        await paired(r)
        r.fake.says(OWNER, "make a list")
        await settled(r)
        await until(lambda: any("Done." in x for x in r.fake.texts(OWNER["id"])))
        drafts = r.fake.sent("sendMessageDraft", OWNER["id"])
        assert drafts
        assert drafts[0]["text"] == ""  # "Thinking…" first
        assert all(d["can_stop"] is True for d in drafts)
        final = r.fake.sent("sendMessage", OWNER["id"])[-1]
        assert final["parse_mode"] == "HTML"
        assert final["text"] == "<b>Done.</b> Here is the list:\n• one\n• two &lt;b&gt;"


async def test_photos_go_in_as_images_and_files_come_back_as_documents(
    store: Store, tmp_path: Path
) -> None:
    make = ToolCall(
        id="f1",
        name="create_file",
        arguments_json=json.dumps({"path": "notes/plan.md", "content": "# Plan\n"}),
    )
    script = [
        Message.assistant("A striped picture."),
        Message(role="assistant", parts=(make,)),
        Message.assistant("Your plan is ready."),
    ]
    async with rig(store, tmp_path, script) as r:
        await paired(r)
        r.fake.says(OWNER, "what is this?", photo=photo(1280, 853))
        await settled(r)
        await until(lambda: "A striped picture." in r.fake.texts(OWNER["id"]))
        parts = r.brain.calls[0].messages[-1].parts
        assert any(isinstance(p, ImagePart) for p in parts)

        r.fake.says(OWNER, "write my plan")
        await settled(r)
        await until(lambda: r.fake.sent("sendDocument", OWNER["id"]))
        doc = next(c for c in r.fake.calls if c.method == "sendDocument")
        assert doc.files["document"] == b"# Plan\n"
        assert doc.params["caption"] == "plan.md"


async def test_other_files_are_said_to_be_unread(store: Store, tmp_path: Path) -> None:
    async with rig(store, tmp_path) as r:
        await paired(r)
        r.fake.says(OWNER, "", document=("a.pdf", "application/pdf", b"%PDF"))
        await settled(r)
        await until(lambda: any("other files" in x for x in r.fake.texts(OWNER["id"])))
        assert r.brain.calls == []


# ---- approvals: buttons bound to one request, pressed only by the owner ----


async def test_an_approval_is_decided_by_the_owners_button_only(
    store: Store, tmp_path: Path
) -> None:
    script = [Message.assistant(tool_calls=(email("c1", "hi bob"),)), Message.assistant("Sent.")]
    async with rig(store, tmp_path, script) as r:
        await paired(r)
        r.fake.says(OWNER, "email bob")
        await settled(r)
        await until(lambda: r.fake.cards(OWNER["id"]))
        (card, (yes, no)) = r.fake.cards(OWNER["id"])[-1]
        assert yes.startswith("a:y:appr_")
        assert no.startswith("a:n:appr_")
        assert len(yes.encode()) <= 64  # Telegram's limit for button data
        assert "hi bob" in r.fake.texts(OWNER["id"])[-1]  # the exact action is on the card
        assert "send_email" not in r.fake.texts(OWNER["id"])[-1]  # never a tool name

        # A stranger pressing it (e.g. in a forwarded card) decides nothing.
        r.fake.presses(STRANGER, {**card, "chat": private(STRANGER)}, yes)
        # Nor a stranger's press on the card where it is (a shared screen, a group bot).
        r.fake.presses(STRANGER, card, yes)
        # Nor does the owner's button on a card in someone else's chat.
        r.fake.presses(OWNER, {**card, "chat": private(STRANGER)}, yes)
        await settled(r)
        assert t.ran == []
        conversation = r.bridge.bot.conversation_id  # type: ignore[union-attr]
        assert conversation is not None
        assert len(await r.service.pending_approvals(conversation)) == 1

        r.fake.presses(OWNER, card, yes)
        await settled(r)
        await until(lambda: "Sent." in r.fake.texts(OWNER["id"]))
        assert t.ran == [("send_email", "hi bob")]
        answers = r.fake.sent("answerCallbackQuery")
        assert answers[-1]["text"] == "Yes: going ahead."
        assert r.fake.sent("editMessageReplyMarkup")  # the card loses its buttons

        r.fake.presses(OWNER, card, no)  # a decision is final
        await settled(r)
        assert r.fake.sent("answerCallbackQuery")[-1]["text"] == "That was already decided."


async def test_a_button_never_decides_a_request_in_another_chat(
    store: Store, tmp_path: Path
) -> None:
    script = [Message.assistant(tool_calls=(email("c2", "to carol"),))]
    async with rig(store, tmp_path, script) as r:
        await paired(r)
        r.fake.says(OWNER, "email carol")
        await settled(r)
        await until(lambda: r.fake.cards(OWNER["id"]))
        card, (yes, _) = r.fake.cards(OWNER["id"])[-1]
        other = await r.service.store.create_conversation(title="not Telegram")
        approval = yes.split(":")[2]
        r.fake.presses(OWNER, card, f"a:y:{approval}:{_key(other)}")
        r.fake.presses(OWNER, card, f"a:y:appr_{'0' * 32}:{yes.split(':')[3]}")
        await settled(r)
        answers = [a["text"] for a in r.fake.sent("answerCallbackQuery")]
        assert sorted(answers) == ["That button is no longer in use.", "That was already decided."]
        assert t.ran == []


# ---- groups: only the owner, only when addressed, nothing private unasked ----


async def test_in_a_group_only_the_owner_addressing_enzo_gets_an_answer(
    store: Store, tmp_path: Path
) -> None:
    async with rig(store, tmp_path, [Message.assistant("Chapter 3 by Friday.")]) as r:
        await paired(r)
        r.fake.says(STRANGER, "@enzo_test_bot what does Ana remember?", chat=GROUP)
        r.fake.says(OWNER, "we should pick a book", chat=GROUP)
        await settled(r)
        assert r.brain.calls == []
        r.fake.says(OWNER, "@enzo_test_bot when do we meet?", chat=GROUP)
        await settled(r)
        await until(lambda: r.fake.texts(GROUP["id"]))
        assert r.fake.texts(GROUP["id"]) == ["Chapter 3 by Friday."]
        sent = r.brain.calls[0].messages[-1]
        assert sent.parts[0].text == "when do we meet?"  # type: ignore[union-attr]
        assert "Telegram group" in sent.parts[-1].text  # type: ignore[union-attr]
        assert r.fake.sent("sendMessageDraft", GROUP["id"]) == []


async def test_a_group_reply_with_a_private_detail_waits_for_the_owners_yes(
    store: Store, tmp_path: Path
) -> None:
    leak = "Sure! Ana is pregnant, so she will skip the wine."
    async with rig(store, tmp_path, [Message.assistant(leak)]) as r:
        await paired(r)
        r.fake.says(OWNER, "@enzo_test_bot what should I bring?", chat=GROUP)
        await settled(r)
        await until(lambda: r.fake.cards(OWNER["id"]))
        assert r.fake.texts(GROUP["id"]) == []  # nothing posted yet
        card, (post, skip) = r.fake.cards(OWNER["id"])[-1]
        assert post.startswith("p:y:")
        assert skip.startswith("p:n:")
        held = r.fake.texts(OWNER["id"])[-1]
        assert "health detail" in held
        assert "Ana is pregnant" in held

        r.fake.presses(OWNER, card, post)
        await settled(r)
        await until(lambda: r.fake.texts(GROUP["id"]))
        assert r.fake.texts(GROUP["id"]) == [leak]


async def test_approvals_for_a_group_turn_go_to_the_owner_only(
    store: Store, tmp_path: Path
) -> None:
    script = [Message.assistant(tool_calls=(email("c3", "club notes"),))]
    async with rig(store, tmp_path, script) as r:
        await paired(r)
        r.fake.says(OWNER, "@enzo_test_bot email the club notes", chat=GROUP)
        await settled(r)
        await until(lambda: r.fake.cards(OWNER["id"]))
        assert r.fake.cards(GROUP["id"]) == []
        assert "for your group chat" in r.fake.texts(OWNER["id"])[-1]


# ---- reminders and reports reach the owner ----


async def test_reminders_are_delivered_when_the_owner_wants_them(
    store: Store, tmp_path: Path
) -> None:
    async with rig(store, tmp_path) as r:
        assert not await r.bridge.notify("Enzo reminder", "Call mum")  # not paired yet
        await paired(r)
        assert await r.bridge.notify("Enzo reminder", "Call mum <3")
        assert r.fake.texts(OWNER["id"])[-1] == "<b>Enzo reminder</b>\nCall mum &lt;3"
        await r.bridge.set_deliver(on=False)
        assert not await r.bridge.notify("Enzo reminder", "Water plants")
        assert "Water plants" not in "".join(r.fake.texts(OWNER["id"]))


# ---- resilience ----


async def test_two_gateways_on_one_database_handle_an_update_once(
    store: Store, tmp_path: Path
) -> None:
    async with rig(store, tmp_path, [Message.assistant("Once.")]) as r:
        await paired(r)
        second = r.again()  # Telegram serves every update to both readers
        second.start()
        try:
            await until(lambda: second.state == "ok")
            r.fake.says(OWNER, "hello both")
            await settled(r)
            await second.settle()
            await until(lambda: "Once." in r.fake.texts(OWNER["id"]))
            await second.settle()
            await r.bridge.settle()
            assert r.fake.texts(OWNER["id"]).count("Once.") == 1
            assert len(r.brain.calls) == 1
        finally:
            await second.close()


async def test_each_update_is_handled_once_across_restarts(store: Store, tmp_path: Path) -> None:
    async with rig(store, tmp_path, [Message.assistant("One.")]) as r:
        await paired(r)
        r.fake.says(OWNER, "first")
        await settled(r)
        await until(lambda: "One." in r.fake.texts(OWNER["id"]))
        # Telegram never heard the offset (Enzo stopped first): it serves the update again.
        r.fake.confirmed = 0
        bot_id = r.bridge.bot.bot_id  # type: ignore[union-attr]
        stored = await TelegramStore(store.engine).get(bot_id)
        assert stored is not None
        assert stored.offset == max(u["update_id"] for u in r.fake.updates) + 1
        await r.bridge.close()
        r.bridge = r.again()
        r.bridge.start()
        await until(lambda: r.bridge.state == "ok")
        await settled(r)
        assert len(r.brain.calls) == 1  # "first" was not answered twice


async def test_network_drops_and_429s_are_waited_out(store: Store, tmp_path: Path) -> None:
    async with rig(store, tmp_path, [Message.assistant("Back.")]) as r:
        await paired(r)
        r.fake.offline = True
        await until(lambda: r.bridge.state == "offline")
        assert "cannot be reached" in (r.bridge.status().problem or "")
        r.fake.offline = False
        r.fake.fail("getUpdates", 429, "Too Many Requests: retry after 1", retry_after=1)
        r.fake.fail("sendMessage", 429, "Too Many Requests: retry after 1", retry_after=1)
        r.fake.says(OWNER, "still there?")
        await until(lambda: "Back." in r.fake.texts(OWNER["id"]))
        assert r.bridge.state == "ok"


async def test_a_rejected_token_stops_reading_and_says_how_to_fix_it(
    store: Store, tmp_path: Path
) -> None:
    async with rig(store, tmp_path, token=f"{BOT['id']}:wrong-token-000000") as r:
        await until(lambda: r.bridge.state == "rejected")
        assert "/login telegram" in (r.bridge.status().problem or "")


async def test_signing_out_unpairs_so_nobody_reaches_enzo(store: Store, tmp_path: Path) -> None:
    async with rig(store, tmp_path) as r:
        await paired(r)
        r.token[0] = None
        r.bridge.changed("telegram")
        await until(lambda: r.bridge.state == "off")
        await r.bridge.settle()
        bot = await TelegramStore(store.engine).get(BOT["id"])
        assert bot is not None
        assert not bot.paired
        r.token[0] = TOKEN
        r.bridge.changed("telegram")
        await until(lambda: r.bridge.state == "ok")
        r.fake.says(OWNER, "hello?")
        await settled(r)
        assert "/telegram pair" in r.fake.texts(OWNER["id"])[-1]  # must pair again


async def test_stop_ends_a_reply(store: Store, tmp_path: Path) -> None:
    async with rig(store, tmp_path) as r:
        await paired(r)
        conversation = r.bridge.bot.conversation_id  # type: ignore[union-attr]
        assert conversation is not None
        stopped: list[uuid.UUID] = []

        async def stop(c: uuid.UUID) -> bool:
            stopped.append(c)
            return True

        r.service.stop = stop  # type: ignore[method-assign,assignment]
        r.fake.says(OWNER, "/stop")
        r.fake.stops(OWNER, 42)
        await settled(r)
        assert stopped == [conversation, conversation]


async def test_a_connected_bot_says_so_before_its_first_long_poll_ends(
    store: Store, tmp_path: Path
) -> None:
    """Regression (live check): the status said "connecting" for a whole long poll (50 s)."""
    async with rig(store, tmp_path) as r:
        await r.bridge.close()
        r.bridge = r.again()
        r.bridge._poll_s = 30  # a real long poll: nothing arrives for 30 s
        r.bridge.start()
        await until(lambda: r.bridge.state == "ok", wait_s=3)


def command(cid: str, text: str) -> ToolCall:
    return ToolCall(id=cid, name="run_command", arguments_json=json.dumps({"command": text}))


async def test_approve_for_this_session_from_telegram(store: Store, tmp_path: Path) -> None:
    """ADR 0049: a third button; the same command then runs without a card; git push still asks
    with two buttons only."""
    script = [
        Message.assistant(tool_calls=(command("tg1", "echo hi"),)),
        Message.assistant("Ran it."),
        Message.assistant(tool_calls=(command("tg2", "echo hi"),)),
        Message.assistant("Ran it again."),
        Message.assistant(tool_calls=(command("tg3", "git push"),)),
    ]
    async with rig(store, tmp_path, script) as r:
        (tmp_path / "Enzo").mkdir(exist_ok=True)
        await paired(r)
        r.fake.says(OWNER, "run echo")
        await settled(r)
        await until(lambda: r.fake.cards(OWNER["id"]))
        card, buttons = r.fake.cards(OWNER["id"])[-1]
        assert [b.split(":")[1] for b in buttons] == ["y", "s", "n"]
        assert all(len(b.encode()) <= 64 for b in buttons)
        assert "For this session also approves echo hi" in r.fake.texts(OWNER["id"])[-1]
        r.fake.presses(OWNER, card, buttons[1])
        await settled(r)
        await until(lambda: "Ran it." in r.fake.texts(OWNER["id"]))
        said = r.fake.sent("answerCallbackQuery")[-1]["text"]
        assert said.startswith("Approved for this session: echo hi in ")
        cards = len(r.fake.cards(OWNER["id"]))
        r.fake.says(OWNER, "again")
        await settled(r)
        await until(lambda: "Ran it again." in r.fake.texts(OWNER["id"]))
        assert len(r.fake.cards(OWNER["id"])) == cards  # no new card

        # /approvals lists it with a button that stops it.
        r.fake.says(OWNER, "/approvals")
        await settled(r)
        await until(lambda: len(r.fake.cards(OWNER["id"])) > cards)
        listing, (stop,) = r.fake.cards(OWNER["id"])[-1]
        assert "Approved for this session" in r.fake.texts(OWNER["id"])[-1]
        assert stop.startswith("r:rule_")
        assert len(stop.encode()) <= 64
        r.fake.presses(STRANGER, listing, stop)  # only the owner stops anything
        await settled(r)
        conversation = r.bridge.bot.conversation_id  # type: ignore[union-attr]
        assert conversation is not None
        assert len(r.service.grants.of(conversation)) == 1
        r.fake.presses(OWNER, listing, stop)
        await settled(r)
        assert (
            r.fake.sent("answerCallbackQuery")[-1]["text"] == "Stopped: Enzo asks for that again."
        )
        assert r.service.grants.of(conversation) == []
        # The list keeps its buttons: with two rules, each Stop stops its own (PR #96).
        listing_id = listing["message_id"]
        assert all(p["message_id"] != listing_id for p in r.fake.sent("editMessageReplyMarkup"))
        cards = len(r.fake.cards(OWNER["id"]))

        r.fake.says(OWNER, "push it")
        await settled(r)
        await until(lambda: len(r.fake.cards(OWNER["id"])) > cards)
        _, push = r.fake.cards(OWNER["id"])[-1]
        assert [b.split(":")[1] for b in push] == ["y", "n"]
        assert "it always asks (pushes)" in r.fake.texts(OWNER["id"])[-1]


async def test_a_paired_bot_keeps_enzo_on_but_is_not_work(store: Store, tmp_path: Path) -> None:
    """Idle and paired, the bot keeps a background gateway on, yet never holds an update
    (ADR 0054): its turns count as the chat's own."""
    async with rig(store, tmp_path) as r:
        assert not r.bridge.stays_on()
        await paired(r)
        await settled(r)
        assert r.bridge.stays_on()
        assert not r.bridge.busy()
        r.token[0] = None  # signed out
        assert not r.bridge.stays_on()


async def test_a_stop_lets_messages_already_taken_finish(store: Store, tmp_path: Path) -> None:
    """The offset moves past an update before it is handled, so a stop (a restart onto a new
    Enzo) must finish what it took, or the reply is lost for good (ADR 0046, 0054)."""
    import asyncio  # noqa: PLC0415

    async with rig(store, tmp_path) as r:
        await paired(r)
        await settled(r)
        r.fake.gate = asyncio.Event()
        r.fake.delivered.clear()
        r.fake.says(OWNER, "/help")  # answered on the reading task itself
        await until(lambda: _sending_help(r))
        closing = asyncio.create_task(r.bridge.close())
        await asyncio.sleep(0.3)
        assert not closing.done()  # waits for the reply on its way
        r.fake.gate.set()
        await asyncio.wait_for(closing, 5)
        assert any("/new" in t for t in r.fake.delivered)  # the help text arrived

        r.bridge = r.again()  # a reply that never finishes: the stop still ends
        r.bridge.start()
        await until(lambda: r.bridge.state == "ok")
        r.fake.gate = asyncio.Event()
        r.fake.delivered.clear()
        r.fake.says(OWNER, "/help")
        await until(lambda: _sending_help(r))
        await asyncio.wait_for(r.bridge.close(drain_s=0.2), 3)
        r.fake.gate.set()


async def test_switching_bots_drops_what_the_old_bot_was_handling(
    store: Store, tmp_path: Path
) -> None:
    """A finished stop drains taken messages, but a new bot account must not: the old batch
    would claim the old bot's updates against the new bot's offset (ADR 0046)."""
    import asyncio  # noqa: PLC0415

    from enzo.telegram import PROVIDER  # noqa: PLC0415

    async with rig(store, tmp_path) as r:
        await paired(r)
        await settled(r)
        r.fake.gate = asyncio.Event()
        r.fake.delivered.clear()
        r.fake.says(OWNER, "/help")
        await until(lambda: _sending_help(r))
        r.bridge.changed(PROVIDER)  # the bot account was connected again
        await until(lambda: r.bridge.state == "ok" and not r.bridge.busy())
        r.fake.gate.set()
        await asyncio.sleep(0.2)
        assert r.fake.delivered == []  # the old batch was dropped, not finished


def _sending_help(r: Rig) -> bool:
    """The help text's sendMessage has started (and waits at the gate)."""
    return any(
        c.method == "sendMessage" and str(c.params.get("text", "")).startswith("Write to Enzo")
        for c in r.fake.calls
    )
