"""The chat's own AI account as a search source (ADR 0128): what is asked of the provider, which
of its pages count, what it costs, and when it is never used."""

import json
from collections.abc import Iterator
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import openai
import pytest

from enzo.brain.adapters.anthropic_brain import AnthropicBrain
from enzo.brain.adapters.anthropic_brain import from_wire as from_claude
from enzo.brain.adapters.openai_brain import OpenAIBrain
from enzo.brain.adapters.openai_brain import from_wire as from_openai
from enzo.brain.config import BrainConfig, load_config
from enzo.brain.errors import RateLimitError
from enzo.brain.fake import ScriptedBrain
from enzo.brain.models import BrainResponse, Message, Usage
from enzo.brain.pricing import cost_usd
from enzo.brain.provider import BrainProvider
from enzo.brain.router import CallRecord, Router
from enzo.context import brain_var
from enzo.search import AccountSearch, OwnSearch, OwnSearchParams, public_sources
from enzo.search.account import SEARCH, read
from enzo.search.sources import Ask, SourceError
from enzo.store.repository import Store
from tests.fakes import fake_key
from tests.search.answers import Web

LINES = "\n".join(
    json.dumps(page)
    for page in (
        {
            "title": "Best quiet keyboards",
            "url": "https://reviews.example/keyboards",
            "snippet": "The Hush 75 is the quietest at 38 dB.",
            "date": "2026-11-02",
        },
        {"title": "Made up", "url": "https://made.example/up", "snippet": "x", "date": None},
    )
)
#: An OpenAI answer in the shape of its web search guide (read 2026-12-24).
OPENAI: dict[str, Any] = {
    "id": "resp_1",
    "object": "response",
    "created_at": 1,
    "model": "gpt-6-luna",
    "status": "completed",
    "parallel_tool_calls": True,
    "tool_choice": "required",
    "tools": [],
    "output": [
        {
            "id": "ws_1",
            "type": "web_search_call",
            "status": "completed",
            "action": {
                "type": "search",
                "query": "quiet keyboard",
                "sources": [
                    {"type": "url", "url": "https://reviews.example/keyboards?utm_source=openai"},
                    {"type": "url", "url": "https://untitled.example/"},
                ],
            },
        },
        {
            "id": "ws_2",
            "type": "web_search_call",
            "status": "completed",
            "action": {"type": "open_page", "url": "https://reviews.example/keyboards"},
        },
        {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "status": "completed",
            "content": [
                {
                    "type": "output_text",
                    "text": LINES,
                    "annotations": [
                        {
                            "type": "url_citation",
                            "url": "https://cited.example/a",
                            "title": "Cited page",
                            "start_index": 0,
                            "end_index": 1,
                        }
                    ],
                }
            ],
        },
    ],
    "usage": {
        "input_tokens": 1000,
        "output_tokens": 100,
        "total_tokens": 1100,
        "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
        "output_tokens_details": {"reasoning_tokens": 0},
    },
}
#: A Claude answer in the shape of its web search page (read 2026-12-24).
CLAUDE: dict[str, Any] = {
    "id": "msg_1",
    "type": "message",
    "role": "assistant",
    "model": "claude-haiku-5-5",
    "stop_reason": "end_turn",
    "stop_sequence": None,
    "content": [
        {
            "type": "server_tool_use",
            "id": "srvtoolu_1",
            "name": "web_search",
            "input": {"query": "quiet keyboard"},
        },
        {
            "type": "web_search_tool_result",
            "tool_use_id": "srvtoolu_1",
            "content": [
                {
                    "type": "web_search_result",
                    "url": "https://reviews.example/keyboards",
                    "title": "Best quiet keyboards",
                    "encrypted_content": "x",
                    "page_age": "November 2, 2026",
                },
                {
                    "type": "web_search_result",
                    "url": "https://second.example/b",
                    "title": "Second page",
                    "encrypted_content": "x",
                    "page_age": None,
                },
            ],
        },
        {"type": "text", "text": LINES},
    ],
    "usage": {
        "input_tokens": 1000,
        "output_tokens": 100,
        "server_tool_use": {"web_search_requests": 1, "web_fetch_requests": 0},
    },
}


def openai_answer(**change: Any) -> BrainResponse:
    from openai.types.responses import Response  # noqa: PLC0415

    return from_openai(Response.model_validate(OPENAI | change), 5.0)


def claude_answer(**change: Any) -> BrainResponse:
    from anthropic.types import Message as Wire  # noqa: PLC0415

    return from_claude(Wire.model_validate(CLAUDE | change), 5.0)


# ---------- what the provider is asked ----------


def test_openai_is_asked_for_its_own_search_and_every_page_it_used() -> None:
    client = openai.AsyncOpenAI(api_key=fake_key("openai"))
    for plan in (False, True):
        brain = OpenAIBrain(model="gpt-6-luna", client=client, plan=plan)
        request = brain.build_request([Message.user("q")], [SEARCH], "required", 100)
        assert request["tools"] == [{"type": "web_search"}]
        assert request["include"] == ["web_search_call.action.sources"]
        assert request["tool_choice"] == "required"
        assert request["store"] is False
        assert ("max_output_tokens" in request) is not plan  # the plan route refuses it


def test_claude_is_asked_for_one_search() -> None:
    request = AnthropicBrain(
        model="claude-haiku-5-5",
        client=anthropic.AsyncAnthropic(api_key=fake_key("anthropic")),
    ).build_request([Message.user("q")], [SEARCH], "auto", 100)
    assert request["tools"] == [
        {"type": "web_search_20250305", "name": "web_search", "max_uses": 1}
    ]
    assert "tool_choice" not in request  # Claude 5.5 refuses a forced tool


# ---------- which pages count ----------


@pytest.mark.parametrize("answer", [openai_answer, claude_answer])
def test_a_page_the_model_made_up_is_dropped(answer: Any) -> None:
    pages = read(answer())
    assert "https://made.example/up" not in [p.url for p in pages]
    first = pages[0]
    assert (first.title, first.url) == ("Best quiet keyboards", "https://reviews.example/keyboards")
    assert first.snippet == "The Hush 75 is the quietest at 38 dB."
    assert first.published is not None


@pytest.mark.parametrize(
    "written",
    [
        "https://reviews.example/keyboards?more",
        "https://reviews.example/keyboards?ref=more",
        "https://reviews.example/keyboards#more",
        "http://m.reviews.example/keyboards/",
    ],
)
def test_a_pages_address_is_the_searchs_own_never_the_models_version(written: str) -> None:
    """What a search found is what the provider's record says, letter for letter."""
    body = json.loads(json.dumps(OPENAI))
    page = {"title": "Best quiet keyboards", "url": written, "snippet": "Quiet.", "date": None}
    body["output"][2]["content"][0]["text"] = json.dumps(page)
    first = read(openai_answer(output=body["output"]))[0]
    assert (first.url, first.snippet) == ("https://reviews.example/keyboards", "Quiet.")


@pytest.mark.parametrize(
    "address",
    [
        "https://other.example/a",
        "HTTP://other.example",
        "www.other.example/a",
        "other.example/a?b=1",
        "(https://other.example/a),",
        "seehttps://other.example/a",
    ],
)
def test_an_address_in_the_models_own_words_is_no_result(address: str) -> None:
    page = {
        "title": f"Quiet {address} keyboards",
        "url": "https://reviews.example/keyboards",
        "snippet": f"The Hush 75: 4.5/5, 38 dB. {address} and/or ISO 9241-410.",
    }
    body = json.loads(json.dumps(OPENAI["output"]))
    body[2]["content"][0]["text"] = json.dumps(page)
    first = read(openai_answer(output=body))[0]
    assert "other.example" not in f"{first.title} {first.snippet}"
    assert first.title.split()[-1] == "keyboards"
    assert first.snippet.startswith("The Hush 75: 4.5/5, 38 dB.")
    assert first.snippet.endswith("and/or ISO 9241-410.")


def test_pages_the_model_left_out_still_count_when_they_have_a_title() -> None:
    assert [p.url for p in read(openai_answer())][1:] == ["https://cited.example/a"]
    assert [p.url for p in read(claude_answer())][1:] == ["https://second.example/b"]


def test_an_answer_without_a_search_is_no_answer() -> None:
    talk = [CLAUDE["content"][2]]
    failed = {
        "type": "web_search_tool_result",
        "tool_use_id": "srvtoolu_1",
        "content": {"type": "web_search_tool_result_error", "error_code": "too_many_requests"},
    }
    for content in (talk, [CLAUDE["content"][0], failed, *talk]):
        with pytest.raises(SourceError, match="did not search"):
            read(claude_answer(content=content))


def test_a_reply_that_is_not_the_lines_asked_for_still_gives_the_pages() -> None:
    chatty = [*CLAUDE["content"][:2], {"type": "text", "text": "Here you go!\n{broken\n[1]"}]
    assert [p.title for p in read(claude_answer(content=chatty))] == [
        "Best quiet keyboards",
        "Second page",
    ]


# ---------- what it costs ----------


def test_each_search_is_counted_and_priced_beside_the_tokens() -> None:
    config = load_config(None)
    luna, haiku = config.brains["gpt-luna"].pricing, config.brains["claude-haiku"].pricing
    assert (openai_answer().usage.web_searches, claude_answer().usage.web_searches) == (1, 1)
    # 1,000 tokens in at $0.10 and 100 out at $0.50 a million, and one search at $0.01.
    assert cost_usd(openai_answer().usage, luna) == pytest.approx(0.0001 + 0.00005 + 0.01)
    assert haiku is not None
    unpriced = haiku.model_copy(update={"web_search": None})
    assert cost_usd(claude_answer().usage, unpriced) is None  # unknown, never free


# ---------- when it is used ----------


@pytest.fixture(autouse=True)
def _no_brain_left() -> Iterator[None]:
    token = brain_var.set(None)
    yield
    brain_var.reset(token)


class Accounts:
    """A router with these providers connected; every brain answers with ``answer``."""

    def __init__(self, *providers: str, answer: Any = None) -> None:
        self.asked: list[str] = []
        self.brain = ScriptedBrain([answer] if answer else [])

        def build(cfg: BrainConfig) -> BrainProvider:
            self.asked.append(cfg.model)
            return self.brain

        config = load_config(None)
        local = BrainConfig(
            api="openai-responses",
            model="gpt-oss",
            provider="ollama",
            base_url="http://127.0.0.1:11434/v1",
            api_key_env="X",
            tier="balanced",
        )
        config = config.model_copy(update={"brains": {**config.brains, "local": local}})
        self.router = Router(config, build=build, available=lambda c: c.provider_name in providers)


ASK = Ask("quiet keyboard", ("quiet", "keyboard"))


@pytest.mark.parametrize("brain", ["local", "grok", "kimi", "gone", None])
async def test_a_chat_on_any_other_ai_never_uses_a_connected_account(brain: str | None) -> None:
    accounts = Accounts("openai", "anthropic", "xai", "moonshot", "ollama")
    brain_var.set(brain)
    source = AccountSearch(accounts.router)
    assert not source.suits(ASK)
    assert await source.find(ASK, httpx2.AsyncClient()) == []
    assert accounts.asked == []


@pytest.mark.parametrize(
    ("brain", "model", "answer"),
    [
        ("gpt-astra", "gpt-6-luna", openai_answer),
        ("claude-opus", "claude-haiku-5-5", claude_answer),
    ],
)
async def test_the_chats_own_provider_searches_with_its_fast_model(
    brain: str, model: str, answer: Any
) -> None:
    accounts = Accounts("openai", "anthropic", answer=answer())
    saved: list[CallRecord] = []

    async def save(calls: Any) -> None:
        saved.extend(calls)

    brain_var.set(brain)
    source = AccountSearch(accounts.router, save)
    assert source.suits(ASK)
    found = await source.find(ASK, httpx2.AsyncClient())
    assert found[0].url == "https://reviews.example/keyboards"
    assert accounts.asked == [model]
    (call,) = accounts.brain.calls
    assert call.tools == (SEARCH,)
    assert "quiet keyboard" in call.messages[0].text
    assert [(c.task, c.outcome) for c in saved] == [("web search", "ok")]


async def test_a_refused_search_is_recorded_and_the_public_sources_go_on() -> None:
    refused = RateLimitError("limit", provider="openai", model="gpt-6-luna")
    accounts = Accounts("openai", "anthropic", answer=refused)
    saved: list[CallRecord] = []

    async def save(calls: Any) -> None:
        saved.extend(calls)

    brain_var.set("gpt-sol")
    async with Web().client() as http:
        own = OwnSearch(http, [AccountSearch(accounts.router, save), *public_sources()])
        out = await own.search(OwnSearchParams(query="PostgreSQL"))
    assert out.no_answer == ["AI account"]
    assert out.results
    assert accounts.asked == ["gpt-6-luna"]  # never another provider's account
    assert [c.outcome for c in saved] == ["rate_limit"]


async def test_other_wordings_never_cost_another_search() -> None:
    accounts = Accounts("openai", answer=openai_answer())
    brain_var.set("gpt-sol")
    async with Web().client() as http:
        own = OwnSearch(http, [AccountSearch(accounts.router), *public_sources()])
        out = await own.search(
            OwnSearchParams(query="quiet keyboard", also=["silent keyboard", "hush keys"])
        )
    assert len(accounts.brain.calls) == 1
    assert out.results[0].url == "https://reviews.example/keyboards"


async def test_the_cost_is_kept_with_the_chat(store: Store) -> None:
    chat = await store.create_conversation()
    accounts = Accounts("openai", answer=openai_answer())
    brain_var.set("gpt-sol")

    async def save(calls: Any) -> None:
        await store.add_brain_calls(chat, calls, "t_1")

    await AccountSearch(accounts.router, save).find(ASK, httpx2.AsyncClient())
    (row,) = await store.brain_calls(chat)
    assert (row.task, row.turn_id, row.brain) == ("web search", "t_1", "gpt-luna")
    assert row.cost_usd == Decimal("0.01015")


OWN = {"api": "openai-responses", "model": "m", "api_key_env": "X", "tier": "fast"}


def test_only_a_provider_enzo_can_read_may_claim_web_search() -> None:
    with pytest.raises(ValueError, match="web_search is only for"):
        BrainConfig.model_validate({**OWN, "provider": "xai", "web_search": True})


def moved(router: Router, *names: str) -> Router:
    """The same router, with these shipped models sent to another server."""
    brains = {
        n: c.model_copy(update={"base_url": "http://127.0.0.1:1/v1"}) if n in names else c
        for n, c in router.config.brains.items()
    }
    config = router.config.model_copy(update={"brains": brains})
    return Router(config, build=router._build, available=router._available)


def test_a_shipped_model_sent_to_another_server_still_loads() -> None:
    """A person's own brains.toml may give a shipped model another address (a local AI, a proxy):
    Enzo refused to start over it."""
    brain = BrainConfig.model_validate(
        {**OWN, "base_url": "http://127.0.0.1:11434/v1", "web_search": True}
    )
    assert not brain.searches_web


async def test_a_chat_on_a_moved_model_never_searches_with_the_account() -> None:
    accounts = Accounts("openai", answer=openai_answer())
    brain_var.set("gpt-astra")
    assert AccountSearch(accounts.router).suits(ASK)
    source = AccountSearch(moved(accounts.router, "gpt-astra"))
    assert not source.suits(ASK)
    assert await source.find(ASK, httpx2.AsyncClient()) == []
    assert accounts.asked == []


async def test_a_moved_fast_model_is_never_asked_to_search() -> None:
    accounts = Accounts("openai", answer=openai_answer())
    brain_var.set("gpt-astra")
    source = AccountSearch(moved(accounts.router, "gpt-luna"))
    assert await source.find(ASK, httpx2.AsyncClient())
    assert "gpt-6-luna" not in accounts.asked


def test_usage_defaults_to_no_search() -> None:
    assert Usage(input_tokens=1, output_tokens=1).web_searches == 0
    assert SimpleNamespace(**SEARCH.model_dump()).hosted == "web_search"
