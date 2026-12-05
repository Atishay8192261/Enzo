"""A web page on another site can make the browser send requests to the gateway: its changes are
refused before any route runs; Enzo's own apps (no Origin, or a local one) are not affected."""

from enzo.store.repository import Store
from tests.gateway.test_api import client, new_conversation, service

EVIL = {"Origin": "https://evil.example"}


async def test_a_change_from_another_site_is_refused_before_it_runs(store: Store) -> None:
    async with client(service(store, {})) as c:
        before = len((await c.get("/conversations")).json())
        r = await c.post("/conversations", json={"kind": "main"}, headers=EVIL)
        assert r.status_code == 403
        assert r.json()["detail"] == "refused: this request came from another website"
        assert len((await c.get("/conversations")).json()) == before  # nothing was made
        chat = await new_conversation(c)
        assert (await c.delete(f"/conversations/{chat}", headers=EVIL)).status_code == 403
        assert (await c.post(f"/conversations/{chat}/stop", headers=EVIL)).status_code == 403


async def test_a_sandboxed_frame_or_a_cross_site_fetch_is_refused(store: Store) -> None:
    async with client(service(store, {})) as c:
        null = await c.post("/conversations", json={"kind": "main"}, headers={"Origin": "null"})
        assert null.status_code == 403
        cross = {"Sec-Fetch-Site": "cross-site"}
        assert (
            await c.post("/conversations", json={"kind": "main"}, headers=cross)
        ).status_code == 403
        lookalike = {"Origin": "http://127.0.0.1.evil.example:8787"}
        assert (
            await c.post("/conversations", json={"kind": "main"}, headers=lookalike)
        ).status_code == 403


async def test_enzos_own_apps_and_reads_go_through(store: Store) -> None:
    async with client(service(store, {})) as c:
        for origin in ("http://127.0.0.1:8787", "http://localhost:5173", "http://[::1]:8787"):
            r = await c.post("/conversations", json={"kind": "main"}, headers={"Origin": origin})
            assert r.status_code == 201, origin
        same = {"Origin": "http://localhost:8787", "Sec-Fetch-Site": "same-origin"}
        assert (
            await c.post("/conversations", json={"kind": "main"}, headers=same)
        ).status_code == 201
        assert (
            await c.post("/conversations", json={"kind": "main"})
        ).status_code == 201  # terminal
        assert (await c.get("/brains", headers=EVIL)).status_code == 200  # a read changes nothing
