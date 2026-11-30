"""``/workflows``, ``/workflow-runs`` and a chat's workflow notices over HTTP (ADR 0032)."""

import httpx2
from pydantic import SecretStr

from enzo.brain import Message
from enzo.config import Settings
from enzo.gateway.app import create_app
from enzo.store.repository import Store
from enzo.workflows import BUILT_IN
from tests.subagents.fakes import call, calls
from tests.workflows.fakes import CATALOG, Flows, flows, until

A, B = "https://a.example/kettle", "https://b.example/kettle"


def client(f: Flows) -> httpx2.AsyncClient:
    settings = Settings(env="test", api_token=SecretStr("t"))
    app = create_app(settings, service=f.rig.service, helpers=f.rig.helpers, workflows=f.flows)
    return httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app),
        base_url="http://enzo",
        headers={"Authorization": "Bearer t"},
    )


def routes() -> dict[str, list[Message]]:
    return {
        f"SWEEP-READ {A}": [calls(call("step", "a1", value="a")), Message.assistant("A: $40.")],
        f"SWEEP-READ {B}": [Message.assistant("B: $35.")],
        "SWEEP-SUM": [Message.assistant("B is cheaper.")],
    }


async def test_workflows_are_listed_without_tool_names(store: Store) -> None:
    f = flows(store, {}, catalog=(*CATALOG, *BUILT_IN))
    async with client(f) as c:
        body = (await c.get("/workflows")).json()
    found = {w["name"]: w for w in body["workflows"]}
    sweep = found["page-sweep"]
    assert (sweep["version"], sweep["fingerprint"]) == (1, CATALOG[0].fingerprint)
    assert sweep["usage"] == "/run page-sweep <pages> ; [focus]"
    assert [(i["name"], i["many"], i["required"]) for i in sweep["inputs"]] == [
        ("pages", True, True),
        ("focus", False, False),
    ]
    assert [(s["name"], s["each"]) for s in sweep["steps"]] == [("read", "pages"), ("sum", None)]
    assert sweep["needs"] is None
    # Gmail is not connected here: the plan says what to do about it.
    assert found["inbox-digest"]["needs"] == (
        "“Inbox digest” reads your Gmail: connect it first (/login google read)."
    )
    # Tool names never reach a client (spec §10.3).
    text = str(body)
    for name in ("read_page", "gmail_search_threads", "github_get_me", "post_note"):
        assert name not in text


async def test_a_run_is_started_listed_shown_step_by_step_and_stopped(store: Store) -> None:
    f = flows(store, routes())
    held = f.rig.brain.hold("SWEEP-SUM", 1)
    async with client(f) as c:
        made = await c.post("/workflows/page-sweep/runs", json={"text": f"{A} {B} ; price"})
        assert made.status_code == 201
        run = made.json()
        assert (run["status"], run["steps"], run["inputs"]) == (
            "running",
            3,
            {"pages": [A, B], "focus": "price"},
        )
        # Steps still at work have no cost yet: that is not an unknown cost (live check).
        assert run["cost_usd"] == 0.0
        # Started from a command with no chat: it reports to a chat of its own.
        chat = run["conversation_id"]
        assert (await c.get(f"/conversations/{chat}")).json()["title"] == "Workflow: Page sweep"
        await until(lambda: _asked(f))
        detail = (await c.get(f"/workflow-runs/{run['id']}")).json()
        assert [(s["title"], s["status"]) for s in detail["step_runs"]] == [
            ("Read a.example/kettle", "done"),
            ("Read b.example/kettle", "done"),
            ("Sum up", "working"),
        ]
        first = detail["step_runs"][0]
        assert first["input"] == f"SWEEP-READ {A}: note price."
        assert first["output"] == "A: $40."
        assert (first["brains"], first["calls"], first["tool_calls"]) == (["main"], 2, 1)
        assert first["chat_id"] is not None  # its own chat, to open
        assert [s["name"] for s in detail["plan_steps"]] == ["read", "sum"]
        listed = (await c.get("/workflow-runs")).json()["runs"]
        assert [(r["id"], r["status"], r["steps_done"]) for r in listed] == [
            (run["id"], "running", 2)
        ]
        stopped = (await c.post(f"/workflow-runs/{run['id']}/stop")).json()
        assert (stopped["stopped"], stopped["run"]["status"]) == (True, "stopped")
        again = (await c.post(f"/workflow-runs/{run['id']}/stop")).json()
        assert again["stopped"] is False
        assert (await c.post("/workflow-runs/999/stop")).status_code == 404
        assert (await c.get("/workflow-runs/999")).status_code == 404
        held.set()
        notices = (await c.get(f"/conversations/{chat}/workflows")).json()
        assert [(n["kind"], n["run"]) for n in notices] == [
            ("started", run["id"]),
            ("stopped", run["id"]),
        ]


async def _asked(f: Flows) -> bool:
    return f.rig.brain.asked["SWEEP-SUM"] >= 1


async def test_a_run_that_cannot_start_says_why_and_leaves_no_chat_behind(store: Store) -> None:
    f = flows(store, {}, catalog=(*CATALOG, *BUILT_IN))
    async with client(f) as c:
        chats = len((await c.get("/conversations")).json())
        bad = await c.post("/workflows/page-sweep/runs", json={"text": "a ; b ; c"})
        assert bad.status_code == 422
        assert "Too many parts" in bad.json()["detail"]
        needs = await c.post("/workflows/check-my-prs/runs", json={"inputs": {"repos": ["a/b"]}})
        assert needs.status_code == 422
        assert needs.json()["detail"].endswith("connect it first (/login github).")
        assert (await c.post("/workflows/nope/runs", json={})).status_code == 404
        assert len((await c.get("/conversations")).json()) == chats
        assert (await c.get("/workflow-runs")).json()["runs"] == []
