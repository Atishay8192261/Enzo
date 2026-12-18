"""What Enzo spent across every chat (``GET /usage``, spec §13): by day, model and chat."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import insert

from enzo.brain import Message
from enzo.brain.fake import ScriptedBrain
from enzo.gateway.spending import TOP_CHATS, spend_of, spending, window
from enzo.store.repository import SpentCall, Store
from enzo.store.schema import BrainCallRow, MessageRow
from tests.gateway.test_api import client, events, new_conversation, service

BERLIN = ZoneInfo("Europe/Berlin")
# Noon in Berlin on 2031-03-12: far from any call another test records.
NOW = datetime(2031, 3, 12, 12, 0, tzinfo=BERLIN)


def row(  # noqa: PLR0913 - one ledger row, every field a test may set
    at: datetime,
    *,
    model: str = "claude-sonnet-5-5",
    provider: str = "anthropic",
    cost: str | None = "0.01",
    billing: str = "usage",
    api_cost: str | None = None,
    tokens: tuple[int, int] = (100, 10),
    chat: uuid.UUID | None = None,
    outcome: str = "ok",
) -> BrainCallRow:
    return BrainCallRow(
        conversation_id=chat,
        brain=model,
        provider=provider,
        model=model,
        task="chat",
        attempt=1,
        started_at=at,
        latency_ms=50.0,
        outcome=outcome,
        input_tokens=tokens[0],
        output_tokens=tokens[1],
        cached_input_tokens=0,
        cache_write_input_tokens=0,
        cost_usd=None if cost is None else Decimal(cost),
        billing=billing,
        api_cost_usd=None if api_cost is None else Decimal(api_cost),
    )


def spent(call: BrainCallRow, title: str | None = "chat", *, by_enzo: bool = False) -> SpentCall:
    return SpentCall(call, call.conversation_id, title, by_enzo)


def test_an_unknown_price_is_counted_apart_never_as_zero() -> None:
    out = spend_of(
        [
            row(NOW, cost="0.25"),
            row(NOW, cost=None),
            row(NOW, billing="plan", cost=None, api_cost="0.5"),
            row(NOW, billing="plan", cost=None, api_cost=None),
        ]
    )
    assert out.cost_usd == 0.25  # only what a key paid at a published price
    assert out.unpriced == 1
    assert (out.plan_calls, out.plan_estimate_usd) == (2, 0.5)
    assert out.plan_unestimated == 1
    assert (out.calls, out.input_tokens, out.output_tokens) == (4, 400, 40)


def test_plan_calls_with_no_estimate_are_counted_apart() -> None:
    """Found live: 243 plan calls over 30 days read "≈$0.139 on a key", the older ones counted as
    $0. A call that answered with no estimate is counted apart; a failed one never had a cost."""
    out = spend_of(
        [
            row(NOW, billing="plan", cost=None, api_cost="0.1"),
            row(NOW, billing="plan", cost=None, api_cost=None),
            row(NOW, billing="plan", cost=None, api_cost=None),
            row(NOW, billing="plan", cost=None, api_cost=None, outcome="rate_limited"),
        ]
    )
    assert (out.plan_calls, out.plan_estimate_usd, out.plan_unestimated) == (4, 0.1, 2)


def test_days_end_at_the_users_midnight() -> None:
    """23:30 UTC on the 11th is already the 12th in Berlin: it counts as today there."""
    late = spent(row(datetime(2031, 3, 11, 23, 30, tzinfo=UTC), cost="1"))
    morning = spent(row(datetime(2031, 3, 11, 9, 0, tzinfo=BERLIN), cost="2"))
    week_ago = spent(row(datetime(2031, 3, 6, 8, 0, tzinfo=BERLIN), cost="4"))
    too_old = spent(row(datetime(2031, 3, 5, 23, 0, tzinfo=BERLIN), cost="8"))
    out = spending([too_old, week_ago, morning, late], NOW, BERLIN, 30)
    assert out.zone == "Europe/Berlin"
    assert out.today.cost_usd == 1
    assert out.week.cost_usd == 1 + 2 + 4  # today and the six days before it
    assert out.total.cost_usd == 15
    assert [(d.day.isoformat(), d.spend.cost_usd) for d in out.per_day] == [
        ("2031-03-12", 1),
        ("2031-03-11", 2),
        ("2031-03-06", 4),
        ("2031-03-05", 8),
    ]


def test_models_and_chats_most_spent_first_and_what_enzo_did_on_its_own() -> None:
    mine, task = uuid.uuid4(), uuid.uuid4()
    calls = [
        spent(row(NOW, model="gpt-6.2-sol", provider="openai", cost="0.1", chat=mine), "Trip"),
        spent(row(NOW, cost="0.3", chat=task), "Price watch", by_enzo=True),
        spent(row(NOW, cost="0.3", chat=task), "Price watch", by_enzo=True),
        # A plan call costs nothing per token, but its estimate still ranks it.
        spent(row(NOW, model="gpt-6.2-sol", provider="openai", billing="plan", cost=None,
                  api_cost="0.6", chat=mine), "Trip"),
    ]  # fmt: skip
    out = spending(calls, NOW, BERLIN, 30)
    assert [(m.model, m.provider, m.spend.calls) for m in out.per_model] == [
        ("gpt-6.2-sol", "openai", 2),
        ("claude-sonnet-5-5", "anthropic", 2),
    ]
    # The trip paid $0.10, the watch $0.60: the plan's $0.60 estimate puts the trip first.
    assert [(c.id, c.title, c.by_enzo) for c in out.top_chats] == [
        (mine, "Trip", False),
        (task, "Price watch", True),
    ]
    assert out.top_chats[0].spend.plan_estimate_usd == 0.6
    assert (out.by_enzo.calls, out.by_enzo.cost_usd) == (2, 0.6)


def test_only_the_top_chats_are_listed() -> None:
    calls = [
        spent(row(NOW, cost=str(i), chat=uuid.uuid4()), f"chat {i}") for i in range(TOP_CHATS + 3)
    ]
    out = spending(calls, NOW, BERLIN, 30)
    assert len(out.top_chats) == TOP_CHATS
    assert out.top_chats[0].title == f"chat {TOP_CHATS + 2}"
    assert out.total.calls == TOP_CHATS + 3  # the totals count every chat


def test_chats_never_shown_by_name_are_one_row_each() -> None:
    def hidden(
        chat: uuid.UUID | None, cost: str, *, temporary: bool = False, by_enzo: bool = False
    ) -> SpentCall:
        return SpentCall(
            row(NOW, cost=cost, chat=chat),
            chat,
            None,
            by_enzo,
            deleted=not temporary,
            temporary=temporary,
        )

    trip, twice = uuid.uuid4(), uuid.uuid4()
    calls = [
        spent(row(NOW, cost="0.06", chat=trip), "Trip"),
        hidden(twice, "0.01", temporary=True),
        *(hidden(uuid.uuid4(), "0.01", temporary=True) for _ in range(TOP_CHATS)),
        hidden(twice, "0.01", temporary=True),  # two calls, still one chat
        # A row of several chats is "Enzo's own" only when every one of them is.
        hidden(uuid.uuid4(), "0.02", by_enzo=True),
        hidden(None, "0.03"),
    ]  # fmt: skip
    out = spending(calls, NOW, BERLIN, 30)
    # Nine rows that all read "A temporary chat" would tell the user nothing and push real
    # chats off the list: they are one row, with how many chats it holds.
    assert [(c.id, c.title, c.temporary, c.deleted, c.chats) for c in out.top_chats] == [
        (None, None, True, False, TOP_CHATS + 1),
        (trip, "Trip", False, False, 1),
        (None, None, False, True, 2),
    ]
    assert out.top_chats[0].spend.calls == TOP_CHATS + 2
    assert [c.by_enzo for c in out.top_chats] == [False, False, False]


def test_a_row_of_unnamed_chats_never_takes_a_named_chats_place() -> None:
    named = [spent(row(NOW, cost="1", chat=uuid.uuid4()), f"chat {i}") for i in range(TOP_CHATS)]
    two = [
        SpentCall(row(NOW, cost="0.6", chat=chat), chat, None, False, temporary=True)
        for chat in (uuid.uuid4(), uuid.uuid4())
    ]
    out = spending([*named, *two], NOW, BERLIN, 30)
    # Neither temporary chat outranks a named one: together ($1.20) they still list beside
    # all eight, never instead of the cheapest.
    assert [c.title for c in out.top_chats] == [None, *(f"chat {i}" for i in range(TOP_CHATS))]
    assert out.top_chats[0].chats == 2


async def test_the_ledger_is_read_across_chats_with_who_started_each(store: Store) -> None:
    mine = await store.create_conversation(title="Plan the trip")
    task = await store.create_conversation(title="Check the price")
    silent = await store.create_conversation()  # nothing saved yet
    binned = await store.create_conversation(title="Surprise party")
    await store.move_to_trash(binned)
    binned_too = await store.create_conversation(title="Gift ideas")
    await store.move_to_trash(binned_too)
    # A temporary chat is never listed by name (ADR 0065), but what it spent still counts.
    passing = await store.create_conversation(title="Doctor results", temporary=True)
    t = datetime(2031, 3, 12, 10, 0, tzinfo=UTC)
    async with store.engine.begin() as conn:
        await conn.execute(
            insert(MessageRow),
            [
                {"conversation_id": mine, "seq": 0, "role": "user", "body": {}, "origin": "user"},
                {"conversation_id": task, "seq": 0, "role": "user", "body": {},
                 "origin": "schedule"},
                {"conversation_id": task, "seq": 1, "role": "user", "body": {}, "origin": "user"},
            ],
        )  # fmt: skip
        for call in (
            row(t, chat=mine),
            row(t + timedelta(minutes=1), chat=task),
            row(t + timedelta(minutes=2), chat=silent),
            row(t + timedelta(minutes=3), chat=None),  # its chat was deleted
            row(t + timedelta(minutes=4), chat=binned),  # its chat is in the trash
            row(t + timedelta(minutes=5), chat=binned_too),
            row(t + timedelta(minutes=6), chat=passing),
            row(t - timedelta(days=40), chat=mine),  # outside the window
        ):
            await conn.execute(
                insert(BrainCallRow).values(
                    {k: v for k, v in vars(call).items() if not k.startswith("_")}
                )
            )
    got = await store.calls_between(t - timedelta(days=1), t + timedelta(hours=1))
    assert [(c.chat, c.title, c.by_enzo, c.deleted, c.temporary) for c in got] == [
        (mine, "Plan the trip", False, False, False),
        (task, "Check the price", True, False, False),  # its first message came from a schedule
        (silent, None, False, False, False),
        (None, None, False, True, False),
        # A chat in the trash reads as deleted, never by its name, but stays its own chat.
        (binned, None, False, True, False),
        (binned_too, None, False, True, False),
        (passing, None, False, False, True),
    ]
    ranked = spending(got, NOW, BERLIN, 30).top_chats
    # Chats never shown by name are one row each: the binned two and the one gone for good.
    deleted = [c for c in ranked if c.deleted]
    assert [(c.id, c.title, c.chats, c.spend.calls) for c in deleted] == [(None, None, 3, 3)]
    assert [(c.id, c.title, c.chats) for c in ranked if c.temporary] == [(None, None, 1)]


def test_the_window_ends_now_even_in_the_hour_clocks_repeat() -> None:
    """The second 1:30 when New York falls back (fold=1) is 06:30 UTC: the window reaches it."""
    new_york = ZoneInfo("America/New_York")
    instant = datetime(2031, 11, 2, 6, 30, tzinfo=UTC)
    local = instant.astimezone(new_york)
    assert (local.hour, local.minute, local.fold) == (1, 30, 1)
    since, until = window(instant, new_york, 1)
    assert until > instant
    assert until - instant < timedelta(minutes=1)
    assert since == datetime(2031, 11, 2, 0, 0, tzinfo=new_york)


async def test_the_route_answers_in_the_users_zone_and_checks_its_input(store: Store) -> None:
    brain = ScriptedBrain([Message.assistant("hi")])
    async with client(service(store, {"m-main": brain})) as c:
        cid = await new_conversation(c)
        events((await c.post(f"/conversations/{cid}/turns", json={"message": "hello"})).text)
        got = await c.get("/usage", params={"zone": "Asia/Kolkata", "days": 7})
        assert got.status_code == 200
        body = got.json()
        assert (body["zone"], body["days"]) == ("Asia/Kolkata", 7)
        assert body["today"]["calls"] >= 1
        assert body["total"]["calls"] >= body["week"]["calls"] >= body["today"]["calls"]
        assert any(m["model"] == "scripted-1" for m in body["per_model"])
        assert (await c.get("/usage", params={"zone": "Mars/Base"})).status_code == 422
        assert (await c.get("/usage", params={"days": 91})).status_code == 422
        assert (await c.get("/usage", params={"days": 0})).status_code == 422
