"""Brain configuration: which brains exist and how tasks route to them (spec §1.3.3, ADR 0010).

Routing lives in a file, not in code, so it can change without a redeploy and is visible in review.
API keys never live here: each brain names the environment variable that holds its key.

Every brain has a tier. Tasks map to tiers, and the router picks the brain of that tier from the
providers the user connected, so no provider is favoured.
"""

import ipaddress
import tomllib
from importlib import resources
from pathlib import Path
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from enzo.brain.pricing import Pricing

type TaskKind = Literal["light", "reading", "hard", "streaming", "computer"]
type Tier = Literal["fast", "balanced", "powerful"]
TIERS: tuple[Tier, ...] = ("fast", "balanced", "powerful")
type Api = Literal["anthropic", "openai-responses"]

#: Names that only a home or office network answers to (RFC 6762, ICANN's .internal).
_OWN_NETWORK = (".local", ".internal", ".lan", ".home.arpa", ".localhost")
ANTHROPIC_EFFORTS = ("low", "medium", "high", "xhigh", "max")
type BrainName = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")]


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class VisionConfig(_Strict):
    """How a brain sees images, as its provider publishes it (spec §1.3.2: never claimed unsourced).

    Enzo downscales every image to fit before sending, so the provider never resizes it on its own
    and its cost is known: an image costs one token per ``patch`` x ``patch`` pixel square, times
    ``multiplier``, rounded up. A size fits when neither side is over ``max_edge`` pixels and it
    needs at most ``max_patches`` squares.
    """

    max_edge: int = Field(gt=0)
    patch: int = Field(gt=0)
    max_patches: int = Field(gt=0)
    multiplier: float = Field(default=1.0, gt=0)
    #: The largest image the provider takes, base64-encoded, in bytes; None: none published.
    max_bytes: int | None = Field(default=None, gt=0)
    #: OpenAI's image ``detail`` setting, sent with each image; None: not sent.
    detail: Literal["low", "high", "auto", "original"] | None = None
    #: Where and when this was read, and what is an estimate.
    source: str = Field(min_length=1)


#: Providers whose own web search Enzo knows how to ask and read.
PROVIDERS_SEARCH = frozenset({"anthropic", "openai"})


class BrainConfig(_Strict):
    api: Api
    model: str = Field(min_length=1)
    #: Provider name recorded in logs and used for replay; defaults from ``api``.
    provider: str | None = None
    base_url: str | None = None
    api_key_env: str = Field(pattern=r"^[A-Z][A-Z0-9_]*$")
    effort: str | None = None
    forced_tool_choice: bool | None = None
    embedding_model: str | None = None
    pricing: Pricing | None = None
    #: fast: cheapest, lowest latency · balanced: everyday default · powerful: hardest tasks.
    tier: Tier
    #: Enzo's pick for this provider in this tier (shown to users, chosen first by routing).
    recommended: bool = False
    #: Why it is or is not recommended, shown in the catalog. Keep it factual and sourced.
    note: str | None = None
    #: The model's context window and longest reply, in tokens, as its provider publishes them.
    #: Left out when unconfirmed: the brain is then budgeted as ``context.default_window``.
    context_window: int | None = Field(default=None, gt=0)
    max_output_tokens: int | None = Field(default=None, gt=0)
    #: Where and when the limits were read (required with them, like a price's source).
    limits_source: str | None = None
    #: Characters per token for the local estimate; default: ``context.chars_per_token``.
    chars_per_token: float | None = Field(default=None, gt=0)
    #: The ``[vision.<name>]`` profile saying how it sees images; None: it cannot see images.
    vision: str | None = None
    #: It can skip the provider's own prompt cache for one request (OpenAI, GPT-5.6 and later),
    #: as a request holding Google Maps content must (ADR 0080 #9). False: no such switch.
    cache_off: bool = False
    #: Toolbox tools are loaded by the provider's tool search (Claude: deferred tools and
    #: references; OpenAI, GPT-5.4 and later: client-run ``tool_search``; ADR 0040 #7), so a
    #: load never rewrites the prompt cache. Off until checked live.
    tool_search: bool = False
    #: Toolbox tools are added to the chat where they were loaded (OpenAI's ``additional_tools``,
    #: also on a ChatGPT plan), not to the list the prompt starts with, so a load never rewrites
    #: the prompt cache (ADR 0134). If OpenAI refuses it, Enzo goes on with the list.
    late_tools: bool = False
    #: Its provider searches the web itself when asked (ADR 0128): used by Enzo's own search for
    #: a chat on this provider. Off for any other server, a local AI above all.
    web_search: bool = False

    @model_validator(mode="after")
    def _web_search_is_known(self) -> Self:
        if self.web_search and self.provider_name not in PROVIDERS_SEARCH:
            msg = "web_search is only for Claude and OpenAI's own GPT models"
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _tool_search_is_claude(self) -> Self:
        if self.tool_search and self.provider_name not in {"anthropic", "openai"}:
            msg = "tool_search is only for Claude and OpenAI's own GPT models"
            raise ValueError(msg)
        if self.late_tools and self.provider_name != "openai":
            msg = "late_tools is only for OpenAI's own GPT models"
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _effort_is_valid(self) -> Self:
        if self.api == "anthropic" and self.effort and self.effort not in ANTHROPIC_EFFORTS:
            msg = f"anthropic effort must be one of {ANTHROPIC_EFFORTS}"
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _limits_are_sourced(self) -> Self:
        if (self.context_window or self.max_output_tokens) and not self.limits_source:
            msg = "context_window and max_output_tokens need limits_source (where they were read)"
            raise ValueError(msg)
        return self

    @property
    def searches_web(self) -> bool:
        """``web_search``, at the provider's own address: a shipped model that a person's
        brains.toml sends to another server has no such search there."""
        return self.web_search and self.base_url is None

    @property
    def provider_name(self) -> str:
        return self.provider or ("anthropic" if self.api == "anthropic" else "openai")

    @property
    def local(self) -> bool:
        """It runs on this computer or in its own network: nothing said to it goes to a company."""
        host = (urlsplit(self.base_url or "").hostname or "").rstrip(".")
        try:
            return not ipaddress.ip_address(host).is_global
        except ValueError:
            return bool(host) and ("." not in host or host.endswith(_OWN_NETWORK))

    @property
    def replays(self) -> str:
        """Whose hidden thinking and calls it is sent back as they were."""
        return "anthropic" if self.api == "anthropic" else self.provider_name


class ClassifyConfig(_Strict):
    """Rules that pick a turn's task before any brain is called: explicit, logged, free."""

    #: A new message longer than this (a pasted document) is a hard task. None: length says
    #: nothing about how hard it is.
    long_message_chars: int | None = Field(default=None, gt=0)


class ContextConfig(_Strict):
    """How every brain's context window is split (spec §1.3.5, §5.2; ADR 0024).

    Configuration, not guessed per call. Of a window, ``margin`` is never filled, the reply's
    tokens are reserved, and the rest is the prompt's hard limit. At the start of a turn the prompt
    must also leave ``task_share`` of that limit free for the new task and stay under ``compact_at``
    (and under the brain's long-context price step); otherwise older turns are summarized first.
    """

    margin: float = Field(default=0.10, ge=0, lt=0.5)
    reply_tokens: int = Field(default=16_000, gt=0)
    task_share: float = Field(default=0.25, ge=0, lt=0.9)
    compact_at: int = Field(default=150_000, gt=0)
    #: Newest turns kept word for word after a compaction (at most a third of the trigger).
    keep_recent: int = Field(default=30_000, ge=0)
    #: The longest summary: the summarizer's ``max_output_tokens``.
    summary_tokens: int = Field(default=16_000, gt=0)
    #: Which tier of the conversation's own provider writes summaries (never another provider).
    summary_tier: Tier = "fast"
    #: Counting: a local estimate first; past this share of a limit, the provider's exact count.
    exact_above: float = Field(default=0.8, gt=0, le=1)
    #: A brain without a confirmed window is budgeted as if it had this one.
    default_window: int = Field(default=128_000, gt=0)
    #: Characters per token of the local estimate, by provider; "default" for any other.
    chars_per_token: dict[str, float] = Field(default_factory=lambda: {"default": 2.0})
    #: A tool result longer than this is stored as a file: the context keeps its start, a pointer.
    tool_inline_chars: int = Field(default=20_000, gt=0)
    #: A message longer than this (a pasted document) is treated the same way.
    paste_inline_chars: int = Field(default=100_000, gt=0)
    #: How much of a stored text stays in the context.
    excerpt_chars: int = Field(default=4_000, gt=0)
    #: The most that recalled memories and past-chat excerpts may add to a message, in tokens.
    recall_tokens: int = Field(default=1_500, gt=0)
    #: A longer tool result (or one with images) is not repeated once its turn ended or a newer
    #: view replaced it: the prompt keeps a pointer to the stored whole (#92).
    retire_chars: int = Field(default=1_500, gt=0)

    @model_validator(mode="after")
    def _is_consistent(self) -> Self:
        if "default" not in self.chars_per_token or min(self.chars_per_token.values()) <= 0:
            msg = "context.chars_per_token needs a positive 'default' entry"
            raise ValueError(msg)
        if self.excerpt_chars >= min(self.tool_inline_chars, self.paste_inline_chars):
            msg = "context.excerpt_chars must be smaller than the inline limits"
            raise ValueError(msg)
        return self

    def ratio(self, brain: BrainConfig) -> float:
        """Characters per token of this brain's local estimate."""
        return brain.chars_per_token or self.chars_per_token.get(
            brain.provider_name, self.chars_per_token["default"]
        )


type MediaKind = Literal["image", "video"]
type MediaApi = Literal["openai-images", "xai-images", "xai-videos", "openai-videos"]
type Quality = Literal["low", "medium", "high"]
type Shape = Literal["square", "portrait", "landscape"]


class TokenRates(_Strict):
    """USD per 1M tokens, for a maker that bills by token (OpenAI images)."""

    text_input: float = Field(ge=0)
    image_input: float = Field(ge=0)
    image_output: float = Field(ge=0)


class MediaPricing(_Strict):
    """What one image or one second of video costs, as the provider publishes it (ADR 0045).

    ``per_image`` / ``flat_per_image`` / ``per_second`` give the cost shown before a paid
    generation; ``token_rates`` turn the reply's usage into what it really cost. A maker the
    provider reports the exact cost for (xAI's ``cost_in_usd_ticks``) records that instead.
    """

    source: str = Field(min_length=1)
    per_image: dict[Quality, dict[Shape, float]] | None = None
    flat_per_image: float | None = Field(default=None, ge=0)
    per_second: float | None = Field(default=None, ge=0)
    token_rates: TokenRates | None = None


class MediaConfig(_Strict):
    """A way to make images or videos with the user's own account (ADR 0045)."""

    kind: MediaKind
    api: MediaApi
    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    base_url: str | None = None
    api_key_env: str = Field(pattern=r"^[A-Z][A-Z0-9_]*$")
    recommended: bool = False
    #: False: the provider has no such API now; ``note`` says why (never offered, never called).
    available: bool = True
    note: str | None = None
    #: None: no confirmed price, so the cost is unknown (never 0).
    pricing: MediaPricing | None = None


class MediaSection(_Strict):
    #: The daily spending limit for images and videos, in USD, until the user sets their own.
    daily_usd: float | None = Field(default=2.0, ge=0)
    models: dict[BrainName, MediaConfig] = Field(default_factory=dict)


class VoiceConfig(_Strict):
    """How voice notes become text, with the user's own account (ADR 0052)."""

    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    base_url: str | None = None
    #: USD per minute of audio as published; None: unknown (never 0).
    per_minute: float | None = Field(default=None, ge=0)
    #: Where the price was read, and when.
    source: str = Field(min_length=1)


class TroubleConfig(_Strict):
    #: So many failed steps in a row, with none working between them, make a job a hard task.
    failed_steps: int = Field(default=3, gt=0)


class RoutingConfig(_Strict):
    #: Tier for any task not listed in ``tasks``.
    default: Tier = "balanced"
    tasks: dict[TaskKind, Tier] = Field(default_factory=dict)
    #: A toolbox a turn works with, and the task that makes its replies (ADR 0133).
    jobs: dict[str, TaskKind] = Field(default_factory=dict)
    #: Brains made for a task: chosen before their provider's recommended one of the same tier.
    made_for: dict[TaskKind, tuple[BrainName, ...]] = Field(default_factory=dict)
    trouble: TroubleConfig = Field(default_factory=TroubleConfig)
    classify: ClassifyConfig = Field(default_factory=ClassifyConfig)


class BrainsConfig(_Strict):
    brains: dict[BrainName, BrainConfig] = Field(min_length=1)
    routing: RoutingConfig = Field(default_factory=RoutingConfig)
    context: ContextConfig = Field(default_factory=ContextConfig)
    #: How models see images, by profile name; each brain names its profile (or none).
    vision: dict[str, VisionConfig] = Field(default_factory=dict)
    #: Image and video makers (ADR 0045).
    media: MediaSection = Field(default_factory=MediaSection)
    #: Voice notes: speech to text (ADR 0052); None: no voice notes.
    voice: VoiceConfig | None = None

    @model_validator(mode="after")
    def _vision_profiles_exist(self) -> Self:
        missing = sorted(
            f"{name} ({b.vision})"
            for name, b in self.brains.items()
            if b.vision is not None and b.vision not in self.vision
        )
        if missing:
            msg = f"brains name vision profiles that are not defined: {', '.join(missing)}"
            raise ValueError(msg)
        return self

    def vision_of(self, brain: str) -> VisionConfig | None:
        """How this brain sees images; None when it cannot (or it is not configured)."""
        cfg = self.brains.get(brain)
        return self.vision[cfg.vision] if cfg is not None and cfg.vision else None

    def sees(self, brain: str) -> bool:
        return self.vision_of(brain) is not None

    @model_validator(mode="after")
    def _names_are_unambiguous(self) -> Self:
        clash = sorted(set(self.brains) & set(TIERS))
        if clash:  # users choose "/model <brain or tier>": a brain may not be named like a tier
            msg = f"brain names cannot be tier names: {', '.join(clash)}"
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _made_for_fits(self) -> Self:
        for task, names in self.routing.made_for.items():
            tier = self.tier_of(task)
            if wrong := [n for n in names if n not in self.brains or self.brains[n].tier != tier]:
                msg = f"routing.made_for.{task} must name {tier} brains: {', '.join(wrong)}"
                raise ValueError(msg)
        return self

    def tier_of(self, task: TaskKind) -> Tier:
        return self.routing.tasks.get(task, self.routing.default)


def load_config(path: Path | None = None) -> BrainsConfig:
    """Load and validate a brains file; with no path, the default shipped with Enzo."""
    if path is None:
        text = resources.files("enzo.brain").joinpath("brains.toml").read_text(encoding="utf-8")
    else:
        text = path.read_text(encoding="utf-8")
    return BrainsConfig.model_validate(tomllib.loads(text))
