"""Auto works with whatever is connected (ADR 0135): every kind of work, for each set of accounts
a person may have. Models are data here; none is asked anything."""

from dataclasses import dataclass
from typing import get_args

import pytest

from enzo.brain.config import BrainConfig, BrainsConfig, TaskKind, load_config
from enzo.brain.provider import BrainProvider
from enzo.brain.router import Availability, NoBrainAvailableError, Router, routes_as

SHIPPED = load_config()
KINDS: tuple[TaskKind, ...] = get_args(TaskKind.__value__)


def brain(model: str, tier: str, provider: str, **more: object) -> dict[str, object]:
    return {
        "api": "openai-responses",
        "model": model,
        "provider": provider,
        "api_key_env": "KEY",
        "base_url": "http://x.example/v1",
        "tier": tier,
        **more,
    }


def catalogue(**brains: dict[str, object]) -> BrainsConfig:
    """The shipped choices over these models only, as a person's own catalogue would be."""
    routing = SHIPPED.routing.model_dump()
    routing["made_for"] = {}
    return BrainsConfig.model_validate({"brains": brains, "routing": routing})


#: A company Enzo does not ship: nothing but data (Gemini's three, enzo-auto/gemini.md).
THREE = catalogue(
    helium=brain("gemini-helium", "balanced", "google"),
    lite=brain("gemini-3.5-flash-lite", "fast", "google"),
    neon=brain("gemini-4-neon", "powerful", "google"),
)
LOCAL = catalogue(local=brain("gpt-oss:20b", "balanced", "local"))
TWO_LOCAL = catalogue(small=brain("small", "fast", "local"), big=brain("big", "powerful", "local"))


def only(*providers: str, without: tuple[str, ...] = ()) -> Availability:
    return lambda c: c.provider_name in providers and c.model not in without


def _none(_cfg: BrainConfig) -> BrainProvider:
    pytest.fail("planning asks no model")


@dataclass(frozen=True)
class Connected:
    """What a person has, and who then does what."""

    config: BrainsConfig
    available: Availability
    reading: str
    everyday: str
    laptop: str
    stuck: str
    #: Reading is handed over: there is another model for it.
    hands_over: bool = True


LUNA, SOL, TERRA, ASTRA = "gpt-6-luna", "gpt-6.2-sol", "gpt-6.1-terra", "gpt-6.2-astra"
LITE, HELIUM, NEON = "gemini-3.5-flash-lite", "gemini-helium", "gemini-4-neon"
HAIKU, SONNET, OPUS = "claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"
GPT_OSS = "gpt-oss:20b"
CASES = {
    "chatgpt": Connected(SHIPPED, only("openai"), LUNA, SOL, TERRA, ASTRA),
    "claude": Connected(SHIPPED, only("anthropic"), HAIKU, SONNET, SONNET, OPUS),
    "gemini": Connected(THREE, only("google"), LITE, HELIUM, HELIUM, NEON),
    "gemini, free key": Connected(
        THREE, only("google", without=(NEON,)), LITE, HELIUM, HELIUM, HELIUM
    ),
    "one local model": Connected(
        LOCAL, only("local"), GPT_OSS, GPT_OSS, GPT_OSS, GPT_OSS, hands_over=False
    ),
    "two local models": Connected(TWO_LOCAL, only("local"), "small", "big", "big", "big"),
    "a plan without luna": Connected(
        SHIPPED, only("openai", without=(LUNA,)), SOL, SOL, TERRA, ASTRA, hands_over=False
    ),
    "a plan with luna alone": Connected(
        SHIPPED, only("openai", without=(SOL, TERRA, ASTRA)), LUNA, LUNA, LUNA, LUNA,
        hands_over=False,
    ),
}  # fmt: skip


def routed(router: Router) -> dict[TaskKind, str]:
    config = router.config
    return {k: config.brains[router.plan(k, affinity="c1").primary].model for k in KINDS}


@pytest.mark.parametrize("name", CASES)
def test_every_kind_of_work_finds_a_model(name: str) -> None:
    has = CASES[name]
    router = Router(has.config, build=_none, available=has.available)
    assert routed(router) == {
        "light": has.reading,
        "reading": has.reading,
        "streaming": has.everyday,
        "computer": has.laptop,
        "hard": has.stuck,
    }
    assert router.has_reader(override=None, affinity="c1") is has.hands_over


@pytest.mark.parametrize("company", ["xai", "moonshot"])
def test_a_company_with_one_kind_of_model_does_everything_with_it(company: str) -> None:
    router = Router(SHIPPED, build=_none, available=only(company))
    assert len(set(routed(router).values())) == 1
    assert not router.has_reader(override=None, affinity="c1")


def test_with_two_companies_a_chat_stays_whole_with_one() -> None:
    """Every kind of work of a chat goes to the company that has it, whichever that is."""
    router = Router(SHIPPED, build=_none, available=only("openai", "anthropic"))
    seen = set()
    for n in range(40):
        companies = {
            SHIPPED.brains[router.plan(k, affinity=f"c{n}", quiet=True).primary].provider_name
            for k in KINDS
        }
        assert len(companies) == 1
        seen |= companies
        assert router.has_reader(override=None, affinity=f"c{n}")
    assert seen == {"openai", "anthropic"}


def test_nothing_connected_says_so() -> None:
    router = Router(SHIPPED, build=_none, available=lambda _c: False)
    assert not router.has_reader(override=None, affinity="c1")
    for kind in KINDS:
        with pytest.raises(NoBrainAvailableError):
            router.plan(kind, affinity="c1")


def test_a_sign_in_added_or_lost_does_not_move_a_chat_that_has_its_company() -> None:
    """It moved: the list of companies grew, and a chat's place in it changed with it."""
    one = Router(SHIPPED, build=_none, available=only("openai"))
    more = Router(SHIPPED, build=_none, available=only("anthropic", "openai", "xai"))
    gone = Router(SHIPPED, build=_none, available=only("anthropic"))
    for n in range(40):
        chat = routes_as(f"c{n}", "openai")
        assert one.plan("streaming", affinity=chat).primary == "gpt-sol"
        assert more.plan("streaming", affinity=chat).primary == "gpt-sol"
        # Signed out: the chat goes on with who is left, and comes back with the sign-in.
        assert gone.plan("streaming", affinity=chat).primary == "claude-sonnet"


def test_a_new_chat_starts_where_there_is_a_model_of_just_the_right_strength() -> None:
    """Grok has only its strongest here: half of all everyday questions went to it."""
    router = Router(SHIPPED, build=_none, available=only("openai", "xai"))
    new = {router.plan("streaming", affinity=f"c{n}", quiet=True).primary for n in range(40)}
    assert new == {"gpt-sol"}
    # A chat that Grok has goes on with it, and a hard job may start with either.
    assert router.plan("streaming", affinity=routes_as("c1", "xai")).primary == "grok"
    hard = {router.plan("hard", affinity=f"c{n}", quiet=True).primary for n in range(40)}
    assert hard == {"gpt-astra", "grok"}


def test_a_chat_stays_with_a_small_model_when_a_company_with_stronger_ones_signs_in() -> None:
    """All that was said to the local model went to the company: it had a model of the asked
    strength. A stronger one the user picks still comes first."""
    both = catalogue(
        small=brain("small", "fast", "local"),
        middle=brain("middle", "balanced", "openai"),
        strong=brain("strong", "powerful", "openai"),
    )
    router = Router(both, build=_none, available=only("local", "openai"))
    chat = routes_as("c1", "local")
    assert {router.plan(k, affinity=chat).primary for k in KINDS} == {"small"}
    assert router.plan("streaming", affinity=chat, override="powerful").primary == "strong"
    assert router.plan("streaming", affinity="c1").primary == "middle"  # a new chat
