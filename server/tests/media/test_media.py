"""Images and videos with the user's own accounts (ADR 0045): the cost first, a daily limit,
every request in the ledger, provenance kept, refusals said as they are."""

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi import Depends, FastAPI
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy import delete

from enzo.agent.loop import ApprovalNeeded, run_turn
from enzo.brain import Message, ToolCall
from enzo.brain.config import BrainsConfig, MediaSection, load_config
from enzo.brain.fake import ScriptedBrain
from enzo.brain.router import Router
from enzo.context import conversation_var
from enzo.gateway.media import media_routes
from enzo.images.store import ImageStore
from enzo.media.ledger import MediaLedger
from enzo.media.providers import (
    MediaBlockedError,
    MediaFailedError,
    downloader,
    openai_cost,
)
from enzo.media.tools import (
    Accounts,
    ImageParams,
    LimitParams,
    Media,
    MediaRefusedError,
    VideoParams,
    media_tools,
)
from enzo.store.repository import Store
from enzo.store.schema import MediaGenerationRow, MediaLimitRow
from enzo.tools import ToolRegistry
from tests.fakes import fake_key
from tests.media.fakes import VIDEO, FakeProviders

SECTION = load_config().media


@pytest.fixture
async def ledger(store: Store) -> MediaLedger:
    async with store.engine.begin() as conn:  # only these tests use the media tables
        await conn.execute(delete(MediaGenerationRow))
        await conn.execute(delete(MediaLimitRow))
    return MediaLedger(store.engine, SECTION.daily_usd)


@pytest.fixture
def fake() -> FakeProviders:
    return FakeProviders()


def make_media(
    ledger: MediaLedger,
    fake: FakeProviders,
    tmp_path: Path,
    *,
    keys: dict[str, str] | None = None,
    plan_only: set[str] = frozenset(),  # type: ignore[assignment]
    section: MediaSection = SECTION,
) -> Media:
    known = {"openai": fake_key("openai"), "xai": fake_key("xai")} if keys is None else keys
    return Media(
        section,
        ledger,
        Accounts(key=known.get, plan_only=lambda p: p in plan_only),
        tmp_path / "Enzo",
        ImageStore(tmp_path / "images"),
        fake.client_for(),
        downloader(fake.http()),
    )


def image(**over: Any) -> ImageParams:
    base: dict[str, Any] = {
        "prompt": "a fox in snow",
        "save_as": "Images/fox.png",
        "realistic": False,
    }
    return ImageParams.model_validate(base | over)


def video(**over: Any) -> VideoParams:
    base: dict[str, Any] = {"prompt": "waves", "save_as": "Videos/waves.mp4", "realistic": False}
    return VideoParams.model_validate(base | over)


async def pinned[P: (ImageParams, VideoParams)](media: Media, p: P) -> P:
    plan = await media.plan(p)
    return p.model_copy(update={"maker": plan.name})


# -- OpenAI images --------------------------------------------------------------------------------


async def test_openai_image_is_saved_kept_with_provenance_and_recorded(
    ledger: MediaLedger, fake: FakeProviders, tmp_path: Path, store: Store
) -> None:
    media = make_media(ledger, fake, tmp_path)
    chat = str(await store.create_conversation())
    token = conversation_var.set(chat)
    try:
        made = await media.make(await pinned(media, image(quality="medium")))
    finally:
        conversation_var.reset(token)
    sent = fake.bodies()[0]
    assert sent == {
        "model": "gpt-image-2",
        "prompt": "a fox in snow",
        "n": 1,
        "size": "1024x1024",
        "quality": "medium",
        "output_format": "png",
        "moderation": "auto",
    }
    assert fake.requests[0].url == "https://api.openai.com/v1/images/generations"
    assert fake.requests[0].headers["authorization"] == f"Bearer {fake_key('openai')}"
    saved = tmp_path / "Enzo/Images/fox.png"
    assert saved.read_bytes().startswith(b"\x89PNG")
    # 20 text tokens at $5/M + 1,056 image tokens at $30/M.
    assert made.cost == "$0.032"
    assert (made.account, made.model, made.path) == ("OpenAI", "gpt-image-2", "Images/fox.png")
    kept = media.images.get(made.image_id or "")
    assert kept is not None
    assert (kept.source, kept.prompt, kept.model) == (
        "generated",
        "a fox in snow",
        "OpenAI gpt-image-2",
    )
    assert kept.chat == chat
    assert kept.words == "an image Enzo made with OpenAI gpt-image-2"
    (row,) = await ledger.recent()
    assert str(row.conversation_id) == chat
    assert (row.outcome, row.maker, row.prompt, row.path) == (
        "made",
        "openai-image",
        "a fox in snow",
        "Images/fox.png",
    )
    assert row.estimated_usd == Decimal("0.053")
    assert row.cost_usd == Decimal("0.03178")


def test_openai_cost_comes_from_usage_tokens() -> None:
    cfg = SECTION.models["openai-image"]
    usage = {
        "input_tokens": 120,
        "input_tokens_details": {"text_tokens": 20, "image_tokens": 100},
        "output_tokens": 4160,
    }
    assert openai_cost(cfg, usage) == Decimal("0.1257")
    # Text output has no published rate: unknown, never a guess.
    usage["output_tokens_details"] = {"text_tokens": 5, "image_tokens": 4155}
    assert openai_cost(cfg, usage) is None
    assert openai_cost(cfg, None) is None
    assert openai_cost(cfg, {"input_tokens": 3, "input_tokens_details": {}}) is None


async def test_a_jpeg_name_asks_for_jpeg(
    ledger: MediaLedger, fake: FakeProviders, tmp_path: Path
) -> None:
    media = make_media(ledger, fake, tmp_path)
    await media.make(await pinned(media, image(save_as="a.jpg", shape="portrait", quality="low")))
    body = fake.bodies()[0]
    assert (body["output_format"], body["size"], body["quality"]) == ("jpeg", "1024x1536", "low")
    assert (tmp_path / "Enzo/a.jpg").read_bytes().startswith(b"\xff\xd8")


async def test_a_safety_refusal_is_said_plainly_and_recorded(
    ledger: MediaLedger, fake: FakeProviders, tmp_path: Path
) -> None:
    fake.mode = "blocked"
    media = make_media(ledger, fake, tmp_path)
    with pytest.raises(MediaBlockedError, match=r"OpenAI's safety system blocked the request"):
        await media.make(await pinned(media, image()))
    assert not (tmp_path / "Enzo/Images/fox.png").exists()
    (row,) = await ledger.recent()
    assert (row.outcome, row.cost_usd, row.estimated_usd) == ("blocked", None, None)
    assert len(fake.requests) == 1  # never retried, never reworded


async def test_a_refused_key_says_so(
    ledger: MediaLedger, fake: FakeProviders, tmp_path: Path
) -> None:
    fake.mode = "auth"
    media = make_media(ledger, fake, tmp_path)
    with pytest.raises(MediaFailedError, match=r"refused the account's key \(401\)"):
        await media.make(await pinned(media, image()))


# -- xAI ------------------------------------------------------------------------------------------


async def test_xai_image_uses_its_exact_cost_and_becomes_the_files_type(
    ledger: MediaLedger, fake: FakeProviders, tmp_path: Path
) -> None:
    media = make_media(ledger, fake, tmp_path)
    made = await media.make(await pinned(media, image(account="xai", shape="landscape")))
    body = fake.bodies()[0]
    assert body == {
        "model": "grok-imagine-image-2.0",
        "prompt": "a fox in snow",
        "n": 1,
        "response_format": "b64_json",
        "aspect_ratio": "3:2",
    }
    assert fake.requests[0].url.host == "api.x.ai"
    assert made.cost == "$0.04"  # 400,000,000 ticks
    assert (tmp_path / "Enzo/Images/fox.png").read_bytes().startswith(b"\x89PNG")


async def test_xai_video_polls_downloads_and_records(
    ledger: MediaLedger, fake: FakeProviders, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("enzo.media.providers.POLL_S", 0.0)
    media = make_media(ledger, fake, tmp_path)
    p = await pinned(media, video(seconds=6, shape="portrait"))
    assert p.maker == "grok-video"  # OpenAI has no video API now
    made = await media.make(p)
    start = fake.bodies()[0]
    assert start == {
        "model": "grok-imagine-video-1.5-lite",
        "prompt": "waves",
        "duration": 6,
        "aspect_ratio": "9:16",
        "resolution": "720p",
    }
    assert fake.polls == 2
    download = fake.requests[-1]
    assert download.url.host == "vidgen.x.ai"
    assert "authorization" not in download.headers  # the key never goes to the file link
    assert (tmp_path / "Enzo/Videos/waves.mp4").read_bytes() == VIDEO
    assert (made.kind, made.cost, made.seconds) == ("video", "$0.12", 6)
    (row,) = await ledger.recent()
    assert (row.kind, row.estimated_usd, row.cost_usd) == (
        "video",
        Decimal("0.12"),
        Decimal("0.12"),
    )


async def test_a_blocked_video_still_records_what_it_cost(
    ledger: MediaLedger, fake: FakeProviders, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("enzo.media.providers.POLL_S", 0.0)
    fake.mode = "video_blocked"
    media = make_media(ledger, fake, tmp_path)
    with pytest.raises(MediaBlockedError, match="safety system blocked the finished video"):
        await media.make(await pinned(media, video()))
    (row,) = await ledger.recent()
    assert (row.outcome, row.cost_usd) == ("blocked", Decimal("0.12"))
    assert not (tmp_path / "Enzo/Videos/waves.mp4").exists()


async def test_a_failed_video_says_why(
    ledger: MediaLedger, fake: FakeProviders, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("enzo.media.providers.POLL_S", 0.0)
    fake.mode = "video_failed"
    media = make_media(ledger, fake, tmp_path)
    with pytest.raises(MediaFailedError, match="engine fell over"):
        await media.make(await pinned(media, video()))


async def test_video_needs_an_account_that_offers_it(
    ledger: MediaLedger, fake: FakeProviders, tmp_path: Path
) -> None:
    media = make_media(ledger, fake, tmp_path, keys={"openai": fake_key("openai")})
    with pytest.raises(MediaRefusedError) as found:
        await media.plan(video())
    words = str(found.value)
    assert "OpenAI has no video API now: OpenAI shut down Sora 2" in words
    assert "Connect a xAI account with /login xai." in words


async def test_a_chatgpt_sign_in_alone_does_not_pay_for_images(
    ledger: MediaLedger, fake: FakeProviders, tmp_path: Path
) -> None:
    media = make_media(ledger, fake, tmp_path, keys={}, plan_only={"openai"})
    with pytest.raises(MediaRefusedError, match="Signing in with ChatGPT does not cover"):
        await media.plan(image(account="openai"))


# -- what is never made ---------------------------------------------------------------------------


async def test_realistic_pictures_of_real_people_are_never_made(
    ledger: MediaLedger, fake: FakeProviders, tmp_path: Path
) -> None:
    media = make_media(ledger, fake, tmp_path)
    with pytest.raises(MediaRefusedError, match="realistic pictures or videos of real people"):
        await media.plan(image(real_people=["A Politician"], realistic=True))
    cartoon = await media.plan(image(real_people=["A Politician"], realistic=False))
    assert "It shows A Politician, not as a real photo." in media.card(
        cartoon, image(real_people=["A Politician"])
    )
    assert fake.requests == []


async def test_nothing_is_made_unless_approved(
    ledger: MediaLedger, fake: FakeProviders, tmp_path: Path
) -> None:
    media = make_media(ledger, fake, tmp_path)
    with pytest.raises(MediaRefusedError, match="not approved"):
        await media.make(image())  # no maker pinned: no card was shown
    with pytest.raises(MediaRefusedError, match="cannot make it now"):
        await media.make(image(maker="openai-video"))
    assert fake.requests == []


async def test_existing_files_and_wrong_types_are_refused(
    ledger: MediaLedger, fake: FakeProviders, tmp_path: Path
) -> None:
    media = make_media(ledger, fake, tmp_path)
    (tmp_path / "Enzo").mkdir()
    (tmp_path / "Enzo/taken.png").write_bytes(b"mine")
    for p, why in (
        (image(save_as="taken.png"), "already exists"),
        (image(save_as="a.gif"), r"must end in \.png or \.jpg"),
        (video(save_as="a.mov"), r"must end in \.mp4"),
        (image(save_as="../out.png"), "outside"),
        (image(save_as="Memory.png"), None),
    ):
        if why is None:
            continue
        with pytest.raises(MediaRefusedError, match=why):
            await media.plan(p)
    assert (tmp_path / "Enzo/taken.png").read_bytes() == b"mine"


# -- the daily limit ------------------------------------------------------------------------------


async def test_the_daily_limit_refuses_before_asking(
    ledger: MediaLedger, fake: FakeProviders, tmp_path: Path
) -> None:
    media = make_media(ledger, fake, tmp_path)
    await ledger.set_limit(Decimal("0.06"))
    await media.make(await pinned(media, image(quality="low")))  # $0.006 card, ~$0.03 real
    spent = await ledger.spent_today()
    assert spent.usd == Decimal("0.03178")
    with pytest.raises(
        MediaRefusedError, match=r"go over the daily limit for images and videos \(\$0.06\)"
    ):
        await media.plan(image(save_as="b.png", quality="medium"))
    ok = await media.plan(image(save_as="b.png", quality="low"))
    assert ok.estimate == Decimal("0.006")
    await ledger.set_limit(None)
    assert (await media.plan(image(save_as="b.png", quality="high"))).limit.daily_usd is None


async def test_the_limit_defaults_from_brains_toml(ledger: MediaLedger) -> None:
    limit = await ledger.limit()
    assert (limit.daily_usd, limit.chosen) == (Decimal("2.0"), False)


# -- the tools in the loop ------------------------------------------------------------------------


def config() -> BrainsConfig:
    return BrainsConfig.model_validate(
        {
            "brains": {
                "b": {"api": "anthropic", "model": "m", "api_key_env": "K", "tier": "balanced"}
            }
        }
    )


async def test_the_card_states_the_cost_and_nothing_runs_before_yes(
    ledger: MediaLedger, fake: FakeProviders, tmp_path: Path
) -> None:
    media = make_media(ledger, fake, tmp_path)
    args = {"prompt": "a fox", "save_as": "fox.png", "realistic": False}
    call = ToolCall(id="c1", name="generate_image", arguments_json=json.dumps(args))
    brain = ScriptedBrain([Message.assistant(tool_calls=(call,))])
    router = Router(config(), build=lambda _c: brain, available=lambda _c: True)
    registry = ToolRegistry(media_tools(media))
    events = [e async for e in run_turn(router, registry, [Message.user("draw a fox")])]
    (asked,) = [e for e in events if isinstance(e, ApprovalNeeded)]
    assert asked.request.summary == (
        "Make a medium-quality square image with your OpenAI account (gpt-image-2), saved as "
        "fox.png: “a fox”. About $0.053, charged to your OpenAI account. Today so far: $0.00 "
        "of the $2.00 daily limit."
    )
    assert asked.request.arguments["maker"] == "openai-image"  # the approval covers the account
    assert fake.requests == []
    assert registry.delivered(call) == "fox.png"


async def test_a_refused_request_is_not_asked_about_and_says_why(
    ledger: MediaLedger, fake: FakeProviders, tmp_path: Path
) -> None:
    media = make_media(ledger, fake, tmp_path)
    args = {"prompt": "x", "save_as": "x.png", "realistic": True, "real_people": ["Someone Famous"]}
    call = ToolCall(id="c1", name="generate_image", arguments_json=json.dumps(args))
    brain = ScriptedBrain([Message.assistant(tool_calls=(call,)), Message.assistant("ok")])
    router = Router(config(), build=lambda _c: brain, available=lambda _c: True)
    events = [
        e async for e in run_turn(router, ToolRegistry(media_tools(media)), [Message.user("x")])
    ]
    assert not [e for e in events if isinstance(e, ApprovalNeeded)]
    sent = brain.calls[-1].messages[-1].parts[0]
    assert "Not made, and nothing was paid" in str(getattr(sent, "content", ""))
    assert fake.requests == []


async def test_raising_the_limit_asks_lowering_does_not(
    ledger: MediaLedger, fake: FakeProviders, tmp_path: Path
) -> None:
    media = make_media(ledger, fake, tmp_path)
    limit_tool = next(t for t in media_tools(media) if t.name == "set_media_limit")
    assert limit_tool.prepare is not None
    lower = await limit_tool.prepare(LimitParams(daily_usd=1.0))
    higher = await limit_tool.prepare(LimitParams(daily_usd=5.0))
    off = await limit_tool.prepare(LimitParams(daily_usd=None))
    assert (lower.ask, higher.ask, off.ask) == (False, True, True)
    assert (
        higher.summary == "Change the daily limit for images and videos from $2.00 to $5.00 a day"
    )


# -- the gateway ----------------------------------------------------------------------------------


async def test_media_routes_show_spending_and_set_the_limit(
    ledger: MediaLedger, fake: FakeProviders, tmp_path: Path
) -> None:
    app = FastAPI()
    app.state.media = make_media(ledger, fake, tmp_path, keys={"xai": fake_key("xai")})
    app.include_router(media_routes(Depends(lambda: None)))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
        seen = (await http.get("/media")).json()
        assert (seen["limit_usd"], seen["limit_chosen"], seen["spent_today_usd"]) == (
            2.0,
            False,
            0.0,
        )
        makers = {m["name"]: m for m in seen["makers"]}
        assert makers["openai-image"]["connected"] is False
        assert makers["grok-image"]["price"] == "$0.04 an image"
        assert makers["openai-video"]["available"] is False
        changed = (await http.put("/media/limit", json={"daily_usd": 0.5})).json()
        assert (changed["limit_usd"], changed["limit_chosen"]) == (0.5, True)
        assert (await http.put("/media/limit", json={"daily_usd": -1})).status_code == 422
