"""Over HTTP with real Postgres: what waits in a chat, from any window (ADR 0117)."""

import asyncio
import uuid

import httpx2

from enzo.brain import Message
from enzo.brain.models import TextPart
from enzo.steer import STEER_NOTE
from enzo.store.repository import Store
from tests.gateway.test_api import client, events, new_conversation, service
from tests.subagents.fakes import RoutedBrain

HI = "HELLO"


async def busy(c: httpx2.AsyncClient, brain: RoutedBrain) -> "tuple[str, asyncio.Task[str]]":
    """A chat whose reply is being written, and the window that reads it."""
    cid = await new_conversation(c)

    async def read() -> str:
        return (await c.post(f"/conversations/{cid}/turns", json={"message": HI})).text

    window = asyncio.create_task(read())
    async with asyncio.timeout(5):
        while not brain.asked[HI]:  # noqa: ASYNC110 - the fake brain has no event for it
            await asyncio.sleep(0.01)
    return cid, window


async def saved(c: httpx2.AsyncClient, cid: str, count: int) -> list[dict[str, object]]:
    async with asyncio.timeout(5):
        while len(waits := (await c.get(f"/conversations/{cid}")).json()["waiting"]) != count:  # noqa: ASYNC110
            await asyncio.sleep(0.01)
    return list(waits)


async def test_any_window_sees_changes_moves_and_takes_back_what_waits(store: Store) -> None:
    replies = [Message.assistant(w) for w in ("Hello.", "Milk.", "Eggs.")]
    brain = RoutedBrain({HI: replies})
    go = brain.hold(HI, 1)
    async with client(service(store, {"m-main": brain})) as c:
        cid, window = await busy(c, brain)
        ids = [str(uuid.uuid4()) for _ in range(3)]
        sent = []
        for n, (turn, text) in enumerate(zip(ids, ("eggs", "tea", "milk"), strict=True)):
            body = {"message": text, "id": turn, "later": True}
            sent.append(asyncio.create_task(c.post(f"/conversations/{cid}/turns", json=body)))
            await saved(c, cid, n + 1)
        eggs, tea, milk = ids
        line = f"/conversations/{cid}/waiting"
        back = await c.delete(f"{line}/{tea}")
        assert (back.status_code, back.json()["text"]) == (200, "tea")
        assert events((await sent[1]).text) == [("taken_back", {})]
        assert (await c.patch(f"{line}/{milk}", json={"message": "oat milk"})).status_code == 204
        assert (await c.put(line, json={"order": [milk, eggs]})).status_code == 204
        waits = await saved(c, cid, 2)
        assert [(w["id"], w["text"], w["later"]) for w in waits] == [
            (milk, "oat milk", True),
            (eggs, "eggs", True),
        ]
        go.set()
        await window
        assert events((await sent[2]).text)[-1][1]["text"] == "Milk."  # moved up: it went first
        assert events((await sent[0]).text)[-1][1]["text"] == "Eggs."
        late = await c.delete(f"{line}/{milk}")
        assert (late.status_code, late.json()["detail"]) == (409, "Enzo has this message already.")
        assert (await c.patch(f"{line}/{milk}", json={"message": "x"})).status_code == 409


async def test_no_window_reaches_into_another_chats_line(store: Store) -> None:
    brain = RoutedBrain({HI: [Message.assistant("Hello."), Message.assistant("Mine.")]})
    go = brain.hold(HI, 1)
    async with client(service(store, {"m-main": brain})) as c:
        cid, window = await busy(c, brain)
        other, mine = await new_conversation(c), str(uuid.uuid4())
        body = {"message": "mine", "id": mine, "later": True}
        sent = asyncio.create_task(c.post(f"/conversations/{cid}/turns", json=body))
        await saved(c, cid, 1)
        line = f"/conversations/{other}/waiting"
        assert (await c.delete(f"{line}/{mine}")).status_code == 409
        assert (await c.patch(f"{line}/{mine}", json={"message": "x"})).status_code == 409
        assert (await c.put(line, json={"order": [mine]})).status_code == 204  # nothing to move
        assert [w["text"] for w in await saved(c, cid, 1)] == ["mine"]
        assert (await c.delete(f"/conversations/{uuid.uuid4()}/waiting/{mine}")).status_code == 404
        go.set()
        await window
        await sent


async def test_a_second_window_follows_the_reply_and_stops_only_the_turn_it_saw(
    store: Store,
) -> None:
    brain = RoutedBrain({HI: [Message.assistant("Hello."), Message.assistant("Next.")]})
    first = brain.hold(HI, 1)
    second = brain.hold(HI, 2)
    async with client(service(store, {"m-main": brain})) as c:
        cid, window = await busy(c, brain)
        seen = (await c.get(f"/conversations/{cid}")).json()["turn"]
        read = len((await c.get(f"/conversations/{cid}/messages")).json())
        live = asyncio.create_task(c.get(f"/conversations/{cid}/live", params={"messages": read}))
        nxt = asyncio.create_task(
            c.post(f"/conversations/{cid}/turns", json={"message": "next", "later": True})
        )
        await saved(c, cid, 1)
        await asyncio.sleep(0.05)  # the second window is listening
        first.set()
        assert events((await live).text)[-1] == events(await window)[-1]
        async with asyncio.timeout(5):
            while brain.asked[HI] < 2:  # noqa: ASYNC110 - as above
                await asyncio.sleep(0.01)
        stop = f"/conversations/{cid}/stop"
        assert (await c.post(stop, json={"turn": seen})).json() == {"stopping": False}
        now = (await c.get(f"/conversations/{cid}")).json()["turn"]
        assert now not in (None, seen)
        assert (await c.post(stop, json={"turn": now})).json() == {"stopping": True}
        assert events((await nxt).text)[-1][1]["stop"] == "cancelled"
        second.set()
        over = await c.get(f"/conversations/{cid}/live")
        assert events(over.text) == [("answered", {})]


async def test_the_chat_says_which_message_joined_a_job(store: Store) -> None:
    """A reopened app shows a message sent while Enzo worked as that, never as a new turn."""
    sent = f"[sent 2026-12-23T12:00:00-08:00] {STEER_NOTE}"
    parts = (TextPart(text="oat milk"), TextPart(text=sent))
    cid = await store.create_conversation()
    joined = Message(role="user", parts=parts)
    told = [Message.user("buy milk"), Message.assistant("On it."), joined]
    await store.save_turn(cid, messages=told)
    async with client(service(store, {"m-main": RoutedBrain({})})) as c:
        shown = (await c.get(f"/conversations/{cid}/messages")).json()
        assert [m.get("joined", False) for m in shown] == [False, False, True]


async def test_another_window_hears_what_was_asked_from_the_start(store: Store) -> None:
    brain = RoutedBrain({HI: [Message.assistant("Hello.")]})
    go = brain.hold(HI, 1)
    async with client(service(store, {"m-main": brain})) as c:
        cid, window = await busy(c, brain)
        turn = (await c.get(f"/conversations/{cid}")).json()["turn"]
        live = asyncio.create_task(c.get(f"/conversations/{cid}/live"))
        await asyncio.sleep(0.05)
        go.set()
        began, *rest = events((await live).text)
        asked = {"turn": turn, "messages": [turn], "origin": "user", "text": HI, "images": []}
        assert began == ("began", asked)
        assert rest == events(await window)
