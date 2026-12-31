import pytest

from enzo.brain import AuthError, Message
from enzo.brain.adapters.anthropic_brain import AnthropicBrain
from enzo.brain.adapters.openai_brain import OpenAIBrain
from enzo.brain.config import load_config
from enzo.brain.factory import PlanLogin, build_brain, has_key
from tests.fakes import fake_key

CFG = load_config()


def test_missing_key_names_the_variable_to_set() -> None:
    with pytest.raises(AuthError, match="set ANTHROPIC_API_KEY"):
        build_brain(CFG.brains["claude-opus"], env={})


def test_builds_a_claude_brain_with_retries_off() -> None:
    brain = build_brain(CFG.brains["claude-opus"], env={"ANTHROPIC_API_KEY": "k"})
    assert isinstance(brain, AnthropicBrain)
    assert (brain.model, brain._client.max_retries, brain._effort) == (
        "claude-opus-5-5",
        0,
        "medium",
    )


def test_tool_search_is_off_unless_configured() -> None:
    cfg = CFG.brains["claude-opus"]
    assert not build_brain(cfg, env={"ANTHROPIC_API_KEY": "k"}).capabilities.tool_search
    on = cfg.model_copy(update={"tool_search": True})
    assert build_brain(on, env={"ANTHROPIC_API_KEY": "k"}).capabilities.tool_search
    gpt = next(c for c in CFG.brains.values() if c.provider_name == "openai")
    gpt_on = gpt.model_copy(update={"tool_search": True})
    assert build_brain(gpt_on, env={gpt.api_key_env: "k"}).capabilities.tool_search


def test_openai_compatible_providers_keep_their_base_url_and_name() -> None:
    brain = build_brain(CFG.brains["grok"], env={"XAI_API_KEY": "k"})
    assert isinstance(brain, OpenAIBrain)
    assert (brain.provider, brain.model) == ("xai", "grok-4.7")
    assert str(brain._client.base_url).rstrip("/") == "https://api.x.ai/v1"
    assert brain._client.max_retries == 0


def test_only_brains_that_can_skip_the_prompt_cache_are_told_to() -> None:
    """ADR 0080 #9: OpenAI's switch exists on GPT-5.6 and later; Grok and Kimi have none."""
    switchable = {name for name, cfg in CFG.brains.items() if cfg.cache_off}
    assert switchable == {"gpt-astra", "gpt-sol", "gpt-luna"}
    for name in sorted(CFG.brains):
        cfg = CFG.brains[name]
        built = build_brain(cfg, env={cfg.api_key_env: "k"})
        assert getattr(built, "_cache_off", False) is cfg.cache_off

    async def token() -> str:
        return "tok"

    plan = build_brain(CFG.brains["gpt-sol"], keys=lambda _p: PlanLogin(token))
    assert isinstance(plan, OpenAIBrain)
    assert plan._cache_off


def test_a_connected_account_wins_over_the_environment() -> None:
    keys = {"anthropic": fake_key("vault")}
    brain = build_brain(
        CFG.brains["claude-opus"], env={"ANTHROPIC_API_KEY": fake_key("env")}, keys=keys.get
    )
    assert isinstance(brain, AnthropicBrain)
    assert brain._client.api_key == fake_key("vault")


def test_the_environment_is_the_fallback_when_not_connected() -> None:
    brain = build_brain(
        CFG.brains["grok"], env={"XAI_API_KEY": fake_key("xai")}, keys=lambda _p: None
    )
    assert isinstance(brain, OpenAIBrain)
    assert brain._client.api_key == fake_key("xai")


def test_missing_key_says_how_to_connect() -> None:
    with pytest.raises(
        AuthError,
        match=r"xai is not connected: run /login xai "
        r"\(or set XAI_API_KEY with ENZO_USE_ENV_KEYS=1\)",
    ):
        build_brain(CFG.brains["grok"], env={}, keys=lambda _p: None)


def test_the_process_environment_is_never_read_implicitly(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression (#24): without an explicit env, OPENAI_API_KEY in the shell must not be used."""
    monkeypatch.setenv("OPENAI_API_KEY", fake_key("shell"))
    with pytest.raises(AuthError, match=r"^openai is not connected: run /login openai$"):
        build_brain(CFG.brains["gpt-sol"])
    assert not has_key(CFG.brains["gpt-sol"])
    assert has_key(CFG.brains["gpt-sol"], {"OPENAI_API_KEY": fake_key("shell")})  # opted in


@pytest.mark.parametrize(
    ("base_url", "role"),
    [
        (None, "developer"),  # OpenAI itself
        ("https://api.openai.com/v1", "developer"),
        ("https://api.x.ai/v1", "developer"),
        ("https://api.moonshot.ai/v1", "developer"),
        ("http://127.0.0.1:11434/v1", "system"),  # Ollama
        ("http://studio.lan:1234/v1", "system"),
    ],
)
def test_a_server_gets_enzos_rules_in_a_role_it_reads(base_url: str | None, role: str) -> None:
    """gpt-oss and others on Ollama leave a developer message out without an error."""
    cfg = CFG.brains["gpt-luna"].model_copy(update={"base_url": base_url})
    brain = build_brain(cfg, env={"OPENAI_API_KEY": fake_key("openai")})
    assert isinstance(brain, OpenAIBrain)
    said = [Message.system("You are Enzo."), Message.user("hi"), Message.system("Be brief.")]
    sent = brain.build_request(said, [], "auto", 100)["input"]
    assert [m["role"] for m in sent] == [role, "user", role]
