"""A turn cut off in the middle (ADR 0116): an approved action never runs twice, nobody guesses how
it ended, and neither the user's message nor what they already read is lost.

"Cut off" here is the task cancelled where it is: like a crash, nothing it would do afterwards
happens. A new service on the same store is the next start."""

import asyncio
import uuid
from collections.abc import AsyncGenerator, Sequence
from pathlib import Path

import pytest
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError

from enzo.agent import service as service_module
from enzo.agent.loop import ApprovalNeeded
from enzo.agent.service import (
    ConversationService,
    ServiceEvent,
    TurnFailed,
    TurnPlan,
    TurnPlanner,
)
from enzo.agent.unfinished import Starting
from enzo.brain import Message, ToolCall
from enzo.brain.fake import ScriptedBrain
from enzo.brain.models import TextDelta, TextPart, ToolResult
from enzo.store.repository import Store
from enzo.store.schema import TurnRow
from enzo.tools import ToolRegistry, tool
from enzo.tools.registry import AFTER_CUT_OFF
from tests.agent import tools as t
from tests.agent.test_loop import make_router

SENT: list[str] = []


class Post:
    """A mail service: it takes the mail, then answers once ``answer`` is set."""

    def __init__(self) -> None:
        self.took = asyncio.Event()
        self.answer = asyncio.Event()


def sending(args: t.Args) -> str:
    return f"Send an email: {args.value}"


def writing(args: t.Args) -> str:
    return f"Writing {args.value}"


def mail(post: Post) -> ToolRegistry:
    @tool(
        name="send",
        description="Send an email.",
        requires_approval=True,
        summary=sending,
        timeout_s=5,
    )
    async def send(args: t.Args) -> t.Out:
        SENT.append(args.value)
        post.took.set()
        await post.answer.wait()
        return t.Out(value="sent")

    @tool(name="look", description="Look.", activity=t.doing, reads=True)
    async def look(args: t.Args) -> t.Out:
        post.took.set()
        await post.answer.wait()
        return t.Out(value="seen")

    @tool(name="write", description="Write a file.", activity=writing)
    async def write(args: t.Args) -> t.Out:
        SENT.append(args.value)
        post.took.set()
        await post.answer.wait()
        return t.Out(value="written")

    return ToolRegistry([send, look, write, t.step])


def call(name: str, value: str, call_id: str = "c1") -> Message:
    made = ToolCall(id=call_id, name=name, arguments_json=f'{{"value": "{value}"}}')
    return Message.assistant(tool_calls=(made,))


def start(store: Store, post: Post, *script: Message) -> ConversationService:
    return ConversationService(store, make_router(ScriptedBrain(list(script))), mail(post))


async def drain(events: AsyncGenerator[ServiceEvent]) -> list[ServiceEvent]:
    return [e async for e in events]


async def cut(service: ConversationService, chat: uuid.UUID) -> None:
    await service.cancel(chat)


def texts(history: Sequence[Message], role: str) -> list[str]:
    return [p.text for m in history if m.role == role for p in m.parts if isinstance(p, TextPart)]


def results(history: Sequence[Message]) -> list[str]:
    return [p.content for m in history for p in m.parts if isinstance(p, ToolResult)]


@pytest.fixture(autouse=True)
def _nothing_sent() -> None:
    SENT.clear()


async def given_up(store: Store, chat: uuid.UUID) -> None:
    """As if this turn had been cut off before: it is not gone on with again (ADR 0117)."""
    async with store._sessions.begin() as session:
        await session.execute(
            update(TurnRow)
            .where(TurnRow.conversation_id == chat)
            .values(crashes=service_module.MAX_CRASHES)
        )


async def waiting(store: Store, post: Post) -> tuple[ConversationService, uuid.UUID, str]:
    """A chat with one open card: send the email."""
    first = start(store, post, call("send", "to Sam"), Message.assistant("Sent."))
    chat = await store.create_conversation()
    await drain(await first.send(chat, "Email Sam"))
    (card,) = await first.pending_approvals(chat)
    return first, chat, card.id


async def test_an_approved_action_cut_off_while_it_ran_never_runs_again(store: Store) -> None:
    post = Post()
    first, chat, card = await waiting(store, post)
    await first.decide(chat, card, approved=True)
    running = asyncio.create_task(drain(await first.resume(chat)))
    await post.took.wait()
    await cut(first, chat)
    await running
    assert SENT == ["to Sam"]

    again = start(store, Post(), Message.assistant("I don't know if it went out."))
    unsure = await again.recover()
    assert "“Send an email: to Sam”" in unsure[chat]
    history = await store.history(chat)
    assert '"error":"unknown"' in results(history)[-1]
    assert "not known whether it went through" in results(history)[-1]
    said = texts(history, "assistant")[-1]
    assert "Enzo was cut off while it was doing this: “Send an email: to Sam”" in said
    assert "please check before asking for it again" in said
    assert await again.pending_approvals(chat) == []

    await drain(await again.resume(chat))  # an app that presses on, or a second window
    assert SENT == ["to Sam"]
    assert await again.recover() == {}  # settled once


async def test_even_with_no_recovery_the_same_yes_never_runs_it_again(store: Store) -> None:
    post = Post()
    first, chat, card = await waiting(store, post)
    await first.decide(chat, card, approved=True)
    running = asyncio.create_task(drain(await first.resume(chat)))
    await post.took.wait()
    await cut(first, chat)
    await running
    again = start(store, Post(), Message.assistant("Not known."))
    await drain(await again.resume(chat))
    assert SENT == ["to Sam"]


async def test_the_next_message_never_hears_that_it_did_not_happen(store: Store) -> None:
    post = Post()
    first, chat, card = await waiting(store, post)
    await first.decide(chat, card, approved=True)
    running = asyncio.create_task(drain(await first.resume(chat)))
    await post.took.wait()
    await cut(first, chat)
    await running
    again = start(store, Post(), Message.assistant("Not known."))
    await drain(await again.send(chat, "Did it go out?"))
    assert "Not run" not in results(await store.history(chat))[-1]
    assert "not known whether it went through" in results(await store.history(chat))[-1]


async def test_a_yes_that_never_started_is_said_to_have_done_nothing(store: Store) -> None:
    _, chat, card = await waiting(store, Post())
    await store.decide(chat, card, approved=True)  # killed before anything acted on it
    await given_up(store, chat)
    again = start(store, Post(), Message.assistant("Shall I?"))
    assert await again.recover() == {}
    history = await store.history(chat)
    assert '"error":"not_run"' in results(history)[-1]
    assert "You said yes to “Send an email: to Sam”" in texts(history, "assistant")[-1]
    await drain(await again.resume(chat))
    assert SENT == []


async def test_a_new_message_after_a_yes_does_not_say_the_card_was_not_answered(
    store: Store,
) -> None:
    """Issue 433: one card has its yes, another still waits, and the user writes instead."""
    two = Message.assistant(
        tool_calls=tuple(
            ToolCall(id=i, name="send", arguments_json=f'{{"value": "{i}"}}')
            for i in ("ann", "bob")
        )
    )
    service = start(store, Post(), two, Message.assistant("Fine."))
    chat = await store.create_conversation()
    await drain(await service.send(chat, "Write to both"))
    card = next(c for c in await service.pending_approvals(chat) if c.call_id == "ann")
    await service.decide(chat, card.id, approved=True)
    await drain(await service.send(chat, "Never mind"))
    ann, bob = results(await store.history(chat))[-2:]
    assert "the user said yes, then sent a new message before this step started" in ann
    assert "said yes" not in bob
    assert SENT == []


async def test_a_copy_of_a_cut_chat_does_not_call_the_step_undone(store: Store) -> None:
    chat = await cut_in(store, "write", "plan.md")
    copy = await start(store, Post()).fork(chat)
    assert "not known whether it went through" in results(await store.history(copy))[-1]


async def test_an_open_card_outlives_a_restart_and_its_yes_runs_once(store: Store) -> None:
    _, chat, card = await waiting(store, Post())
    post = Post()
    post.answer.set()
    again = start(store, post, Message.assistant("Sent."))
    assert await again.recover() == {}
    assert [r.id for r in await again.pending_approvals(chat)] == [card]
    await again.decide(chat, card, approved=True)
    await drain(await again.resume(chat))
    assert SENT == ["to Sam"]


async def test_nothing_runs_when_its_start_cannot_be_put_on_record(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, chat, card = await waiting(store, Post())
    await first.decide(chat, card, approved=True)
    save = store.save_turn

    async def full(*args: object, **kw: object) -> None:
        if kw.get("starting"):
            msg = "disk full"
            raise OSError(msg)
        await save(*args, **kw)  # type: ignore[arg-type]

    monkeypatch.setattr(store, "save_turn", full)
    events = await drain(await first.resume(chat))
    assert isinstance(events[-1], TurnFailed)
    assert SENT == []


async def test_a_call_on_record_as_started_cannot_start_again(store: Store) -> None:
    chat = await store.create_conversation()
    one = [Starting("c1", "Send it", "appr_1")]
    await store.save_turn(chat, messages=[], starting=one, running=True)
    with pytest.raises(IntegrityError):
        await store.save_turn(chat, messages=[], starting=one, running=True)


async def test_the_message_is_kept_before_the_model_is_asked(store: Store) -> None:
    post = Post()
    first = start(store, post, call("look", "it"), Message.assistant("Seen."))
    chat = await store.create_conversation()
    running = asyncio.create_task(drain(await first.send(chat, "Look at it")))
    await post.took.wait()
    assert texts(await store.history(chat), "user")[0] == "Look at it"
    await cut(first, chat)
    await running
    await given_up(store, chat)
    again = start(store, Post())
    assert await again.recover() == {}  # nothing the user said yes to is in doubt
    history = await store.history(chat)
    assert "its result was lost" in results(history)[-1]
    assert "Enzo was cut off before it" in texts(history, "assistant")[-1]


async def cut_in(store: Store, tool_name: str, value: str) -> uuid.UUID:
    """A chat cut off while ``tool_name``, which needs no yes, ran."""
    post = Post()
    first = start(store, post, call(tool_name, value))
    chat = await store.create_conversation()
    running = asyncio.create_task(drain(await first.send(chat, "Go")))
    await post.took.wait()
    await cut(first, chat)
    await running
    return chat


async def test_a_cut_step_that_needed_no_yes_waits_for_the_user_before_it_is_done_again(
    store: Store,
) -> None:
    """Security review: only a step that just reads may be repeated by Enzo itself."""
    chat = await cut_in(store, "write", "plan.md")
    done = Post()
    done.answer.set()
    again = start(
        store,
        done,
        call("write", "the plan.md", "c2"),  # worded another way: still the same kind of step
        Message.assistant("Written."),
        call("write", "more.md", "c3"),
        Message.assistant("And more."),
    )
    assert "“Writing plan.md”" in (await again.recover())[chat]
    history = await store.history(chat)
    assert '"error":"unknown"' in results(history)[-1]
    assert "“Writing plan.md”" in texts(history, "assistant")[-1]

    events = await drain(await again.send(chat, "Go on"))
    assert SENT == ["plan.md"]
    (card,) = [e.request for e in events if isinstance(e, ApprovalNeeded)]
    assert card.summary == "Writing the plan.md"
    assert card.session is None
    assert card.always == AFTER_CUT_OFF
    await again.decide(chat, card.id, approved=True)
    await drain(await again.resume(chat))
    assert SENT == ["plan.md", "the plan.md"]
    await drain(await again.send(chat, "And more"))  # the user settled it: no card any more
    assert SENT == ["plan.md", "the plan.md", "more.md"]


async def test_a_cut_step_that_only_reads_may_simply_be_done_again(store: Store) -> None:
    chat = await cut_in(store, "look", "it")
    done = Post()
    done.answer.set()
    again = start(store, done, call("look", "it", "c2"), Message.assistant("Seen."))
    assert await again.recover() == {}
    assert "Do it again if needed" in results(await store.history(chat))[-1]
    events = await drain(await again.send(chat, "Go on"))
    assert not [e for e in events if isinstance(e, ApprovalNeeded)]
    assert "seen" in results(await store.history(chat))[-1]


async def test_the_words_already_read_are_kept(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service_module, "SAID_EVERY_S", 0.0)
    first = start(store, Post(), Message.assistant("The answer is forty-two, because of this."))
    chat = await store.create_conversation()
    events = await first.send(chat, "Why?")
    kept = asyncio.Event()
    keep = store.said_so_far

    async def said(conversation_id: uuid.UUID, text: str) -> None:
        await keep(conversation_id, text)
        kept.set()
        await asyncio.Event().wait()  # cut here: the reply never ends

    monkeypatch.setattr(store, "said_so_far", said)
    await kept.wait()
    await cut(first, chat)
    await drain(events)
    await given_up(store, chat)
    await start(store, Post()).recover()
    reply = texts(await store.history(chat), "assistant")[-1]
    assert reply == (
        "The\n\nEnzo was cut off before it finished this reply."
    )  # the brain said one word before the cut


async def test_steps_that_were_done_are_not_asked_for_again(store: Store) -> None:
    class Dies(ScriptedBrain):
        async def chat(self, *args: object, **kw: object):  # type: ignore[no-untyped-def]
            if self._script:
                return await super().chat(*args, **kw)  # type: ignore[arg-type]
            asked.set()
            return await asyncio.Event().wait()

    asked = asyncio.Event()
    brain = Dies([call("step", "one")])
    first = ConversationService(store, make_router(brain), mail(Post()))
    chat = await store.create_conversation()
    running = asyncio.create_task(drain(await first.send(chat, "Do one")))
    await asked.wait()
    await cut(first, chat)
    await running
    await given_up(store, chat)
    await start(store, Post()).recover()
    said = texts(await store.history(chat), "assistant")[-1]
    assert "say “go on” instead of sending it again" in said


async def test_a_stop_keeps_what_was_done_and_does_not_call_an_action_undone(store: Store) -> None:
    post = Post()
    both = Message.assistant(
        tool_calls=(
            ToolCall(id="c1", name="step", arguments_json='{"value": "one"}'),
            ToolCall(id="c2", name="send", arguments_json='{"value": "to Sam"}'),
        )
    )
    service = start(store, post, both)
    chat = await store.create_conversation()
    await drain(await service.send(chat, "Do both"))
    (card,) = await service.pending_approvals(chat)
    await service.decide(chat, card.id, approved=True)
    running = asyncio.create_task(drain(await service.resume(chat)))
    await post.took.wait()
    await asyncio.sleep(0.2)  # the other step takes 0.1 s
    await service.stop(chat)
    await running
    one, sent = results(await store.history(chat))
    assert "did one" in one
    assert '"error":"stopped"' in sent
    assert "may have gone through" in sent


async def test_closing_keeps_every_word_said(store: Store) -> None:
    post = Post()
    first = start(store, post, call("look", "it"))
    chat = await store.create_conversation()
    running = asyncio.create_task(drain(await first.send(chat, "Look")))
    await post.took.wait()
    # Less than a second ago: not kept yet.
    await first._saying[chat].hear(TextDelta(text="Half a rep"))
    await first.close()
    await running
    assert (await store.unfinished(chat)).said == "Half a rep"


async def test_closing_waits_until_the_end_of_a_turn_is_written_down(store: Store) -> None:
    """The chat is free and the app has its answer, but a helper's report is still being saved."""

    class Planner(TurnPlanner):
        async def plan(self, *_args: object, **_kw: object) -> TurnPlan:
            return TurnPlan()

        async def step_saved(self, *_args: object) -> None:
            pass

        async def turn_done(self, *_args: object) -> None:
            await free.wait()
            written.append("report")

    free, written = asyncio.Event(), list[str]()
    service = start(store, Post(), Message.assistant("Done."))
    service.planner = Planner()
    await drain(await service.send(await store.create_conversation(), "Go"))
    closing = asyncio.create_task(service.close())
    await asyncio.wait([closing], timeout=0.05)
    assert not closing.done()
    free.set()
    await closing
    assert written == ["report"]


async def test_closing_that_is_cut_names_the_chats_it_did_not_get_to(
    store: Store, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    post = Post()
    service = start(store, post, call("look", "it"))
    chat = await store.create_conversation()
    running = asyncio.create_task(drain(await service.send(chat, "Look")))
    await post.took.wait()
    await service._saying[chat].hear(TextDelta(text="Half a rep"))

    async def hangs(*_args: object) -> None:
        await asyncio.Event().wait()

    monkeypatch.setattr(store, "said_so_far", hangs)
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.05):
            await service.close()
    (line,) = [r for r in caplog.records if r.message == "turn.not_saved"]
    assert line.__dict__["conversations"] == [str(chat)]
    monkeypatch.undo()
    await service.close()
    await running


async def test_the_last_request_is_known_after_a_crash_in_mid_reply(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Seen with a real model on a Mac: the message was gone, and Enzo said the last request was
    the one before it."""
    monkeypatch.setattr(service_module, "SAID_EVERY_S", 0.0)
    brain = ScriptedBrain([Message.assistant("Blue."), Message.assistant("Tides come from it.")])
    first = ConversationService(store, make_router(brain), mail(Post()))
    chat = await store.create_conversation()
    await drain(await first.send(chat, "Name a color"))
    async for event in await first.send(chat, "Explain the moon"):
        if isinstance(event, TextDelta):
            break
    await cut(first, chat)

    asked = ScriptedBrain([Message.assistant("The moon.")])
    again = ConversationService(store, make_router(asked), mail(Post()))
    await again.recover()
    await drain(await again.send(chat, "What did I ask you last?"))
    heard = "\n".join(texts(asked.calls[-1].messages, "user"))
    assert "Explain the moon" in heard


async def test_a_line_added_before_a_crash_is_not_added_again(store: Store, tmp_path: Path) -> None:
    """Seen with a real model on a Mac: an approved command had changed a file, Enzo said "the
    earlier command was not run" and added the line a second time."""
    file = tmp_path / "list.txt"
    done = asyncio.Event()

    @tool(name="add_line", description="Add.", requires_approval=True, summary=writing)
    async def add_line(args: t.Args) -> t.Out:
        with file.open("a") as f:
            f.write(args.value + "\n")
        done.set()
        await asyncio.sleep(0 if again else 60)  # killed right after the file changed
        return t.Out(value="added")

    def started(brain: ScriptedBrain) -> ConversationService:
        return ConversationService(store, make_router(brain), ToolRegistry([add_line]))

    again = False
    first = started(ScriptedBrain([call("add_line", "milk")]))
    chat = await store.create_conversation()
    await drain(await first.send(chat, "Add milk to my list"))
    (card,) = await first.pending_approvals(chat)
    await first.decide(chat, card.id, approved=True)
    running = asyncio.create_task(drain(await first.resume(chat)))
    await done.wait()
    await cut(first, chat)
    await running

    again = True
    brain = ScriptedBrain([call("add_line", "milk", "c2"), Message.assistant("Added.")])
    second = started(brain)
    await second.recover()
    await drain(await second.send(chat, "Is it on my list?"))
    heard = "\n".join(results(brain.calls[0].messages))
    assert "not known whether it went through" in heard
    assert "Not run" not in heard
    assert file.read_text() == "milk\n"  # a second one waits for the user
    assert len(await second.pending_approvals(chat)) == 1


async def test_a_yes_and_a_no_together_are_told_apart_after_a_crash(store: Store) -> None:
    """From PR 460: only what had started may have happened."""
    post = Post()
    two = Message.assistant(
        tool_calls=tuple(
            ToolCall(id=i, name="send", arguments_json=f'{{"value": "{i}"}}')
            for i in ("ann", "bob")
        )
    )
    first = start(store, post, two)
    chat = await store.create_conversation()
    await drain(await first.send(chat, "Write to both"))
    for card in await first.pending_approvals(chat):
        await first.decide(chat, card.id, approved=card.call_id == "ann")
    running = asyncio.create_task(drain(await first.resume(chat)))
    await post.took.wait()
    await cut(first, chat)
    await running
    await start(store, Post()).recover()
    ann, bob = results(await store.history(chat))[-2:]
    assert '"error":"unknown"' in ann
    assert '"error":"declined"' in bob
    assert SENT == ["ann"]
