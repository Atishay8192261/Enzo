"""``/ideas`` and the main chat over HTTP (ADR 0059)."""

import asyncio
import uuid

from enzo.brain import Message
from enzo.ideas import Ideas
from enzo.store.repository import Store
from tests.gateway.test_api import client, new_conversation, service


async def test_ideas_are_kept_listed_started_and_dismissed(store: Store) -> None:
    svc = service(store, {})
    async with client(svc) as c:
        assert (await c.get("/ideas")).status_code == 503  # no Ideas: said plainly
        svc.ideas = ideas = Ideas(store.engine)
        r = await c.post("/ideas", json={"text": "Learn the cello"})
        assert r.status_code == 201
        mine = r.json()
        assert (mine["text"], mine["source"], mine["status"]) == ("Learn the cello", "user", "open")
        theirs = await ideas.add("Back up the photos", "enzo", why="The disk is 95% full.")
        listed = (await c.get("/ideas")).json()
        assert [(i["id"], i["why"]) for i in listed] == [
            (theirs.id, "The disk is 95% full."),
            (mine["id"], None),
        ]
        started = await c.patch(f"/ideas/{mine['id']}", json={"status": "started"})
        assert started.json()["status"] == "started"
        await c.patch(f"/ideas/{theirs.id}", json={"status": "dismissed"})
        assert (await c.get("/ideas")).json() == []
        closed = (await c.get("/ideas", params={"which": "closed"})).json()
        assert {i["status"] for i in closed} == {"started", "dismissed"}
        # Refusals are plain; an unknown idea is a 404; only the two outcomes are accepted.
        secret = await c.post("/ideas", json={"text": "my password is hunter2"})
        assert secret.status_code == 422
        assert "never kept" in secret.json()["detail"]
        assert (await c.patch("/ideas/999", json={"status": "started"})).status_code == 404
        bad = await c.patch(f"/ideas/{mine['id']}", json={"status": "open"})
        assert bad.status_code == 422


async def test_the_main_chat_is_made_once_listed_first_and_can_move(store: Store) -> None:
    async with client(service(store, {})) as c:
        older = await new_conversation(c)
        await store.save_turn(
            uuid.UUID(older), messages=[Message.user("hi"), Message.assistant("hello")]
        )
        await new_conversation(c)  # no messages: never listed
        main = (await c.post("/conversations/main")).json()["id"]
        assert (await c.post("/conversations/main")).json()["id"] == main  # the same one
        info = (await c.get(f"/conversations/{main}")).json()
        assert (info["title"], info["pinned"]) == ("Main chat", True)
        # Listed first, even before its first message (and newer chats come after it).
        listed = (await c.get("/conversations")).json()
        assert [(x["id"], x["pinned"]) for x in listed] == [(main, True), (older, False)]
        assert listed[0]["messages"] == 0
        # Another chat becomes the main one; the old one stays as an ordinary chat.
        assert (await c.put(f"/conversations/{older}/pin")).status_code == 204
        assert (await c.post("/conversations/main")).json()["id"] == older
        assert (await c.get(f"/conversations/{main}")).json()["pinned"] is False
        # In the trash, it frees the place: the next ask makes a new main chat.
        await c.delete(f"/conversations/{older}")
        fresh = (await c.post("/conversations/main")).json()["id"]
        assert fresh not in (older, main)
        assert (await c.put(f"/conversations/{older}/pin")).status_code == 404
        assert (await c.post("/conversations/main")).json()["id"] == fresh  # nothing changed


async def test_apps_asking_at_once_get_the_same_main_chat(store: Store) -> None:
    found = await asyncio.gather(*(store.main_chat() for _ in range(5)))
    assert len(set(found)) == 1


async def test_chat_tools_still_see_recent_chats_first_not_the_main_chat(store: Store) -> None:
    """Only the apps' chat list puts the main chat first: the tools that look up "the last
    chat" (list_chats, read_chat) keep recency and skip an empty main chat."""
    main = await store.main_chat()
    assert main not in {c.id for c in await store.chats(50)}  # empty: nothing to read
    await store.save_turn(main, messages=[Message.user("earlier"), Message.assistant("ok")])
    side = await store.create_conversation(title="side")
    await store.save_turn(side, messages=[Message.user("hi"), Message.assistant("hello")])
    assert [c.id for c in await store.chats(1)] == [side]  # the newest, not the pinned one
    assert [c.id for c in await store.chats(1, main_first=True)] == [main]
