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


async def test_another_local_page_on_another_port_is_refused(store: Store) -> None:
    """Any program on this computer can serve pages on localhost (a dev server, a tool's local
    page): the same host on another port is another origin, so its changes are refused too."""
    async with client(service(store, {})) as c:
        other = {"Host": "localhost:8787", "Origin": "http://localhost:3000"}
        assert (
            await c.post("/conversations", json={"kind": "main"}, headers=other)
        ).status_code == 403
        same_site = {"Host": "localhost:8787", "Sec-Fetch-Site": "same-site"}
        assert (
            await c.post("/conversations", json={"kind": "main"}, headers=same_site)
        ).status_code == 403
        # A page whose own domain was rebound to 127.0.0.1 is same-origin with itself.
        rebound = {"Host": "evil.example:8787", "Origin": "http://evil.example:8787"}
        assert (
            await c.post("/conversations", json={"kind": "main"}, headers=rebound)
        ).status_code == 403
        other_scheme = {"Host": "localhost:8787", "Origin": "https://localhost:8787"}
        assert (
            await c.post("/conversations", json={"kind": "main"}, headers=other_scheme)
        ).status_code == 403


async def test_enzos_own_apps_and_reads_go_through(store: Store) -> None:
    async with client(service(store, {})) as c:
        # The gateway serving its web app, or Vite's dev server forwarding it (Host kept).
        for host in ("127.0.0.1:8787", "localhost:5173", "[::1]:8787", "LOCALHOST:8787"):
            r = await c.post(
                "/conversations",
                json={"kind": "main"},
                headers={"Host": host, "Origin": f"http://{host.lower()}"},
            )
            assert r.status_code == 201, host
        same = {
            "Host": "localhost:8787",
            "Origin": "http://localhost:8787",
            "Sec-Fetch-Site": "same-origin",
        }
        assert (
            await c.post("/conversations", json={"kind": "main"}, headers=same)
        ).status_code == 201
        assert (
            await c.post("/conversations", json={"kind": "main"})
        ).status_code == 201  # terminal
        assert (await c.get("/brains", headers=EVIL)).status_code == 200  # a read changes nothing
