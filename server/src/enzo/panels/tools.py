"""The brain's panel tools (ADR 0101 #5, #6): ``make_panel`` and ``show_panel``.

- ``make_panel`` runs the prompt once and returns a preview for the chat to show. It starts
  nothing on its own: the panel is added only when the user says yes to that preview (its
  token goes back with their yes), so a page cannot plant a panel that spends model runs.
- ``show_panel`` fills the panel whose own chat this is, with blocks checked against the schema.
"""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from enzo.context import current_conversation
from enzo.panels.blocks import MAX_BLOCKS, Block, Blocks
from enzo.panels.runner import PanelRunner
from enzo.panels.store import EVERY_WORDS, PROMPT_CHARS, TITLE_CHARS, Every, PanelRefusedError
from enzo.schedule.tools import user_zone
from enzo.tools.registry import Tool, plain_words, tool

ACTIVITY_CHARS = 60


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MakeParams(_Params):
    title: str = Field(
        min_length=2, max_length=TITLE_CHARS, description="The panel's name: 'Packages'."
    )
    icon: Annotated[str, Field(pattern=r"^[a-z][a-z-]{1,19}$")] = Field(
        description="One lowercase word for its icon: 'package', 'sun', 'chart', 'calendar'."
    )
    prompt: str = Field(
        min_length=5,
        max_length=PROMPT_CHARS,
        description=(
            "What it shows, in the user's words, as an instruction to run on each refresh: "
            "'My packages: what is coming and when.'"
        ),
    )
    every: Literal["hourly", "daily", "weekdays", "weekly"] = Field(
        default="daily", description="How often it refreshes. Each refresh is one model run."
    )


class ShowParams(_Params):
    blocks: Blocks = Field(
        description=(
            f"What the panel shows: 1 to {MAX_BLOCKS} blocks, plain text only (**bold** is the "
            "only markup). Keep it short: a number, a few rows, a sentence."
        )
    )


class Preview(BaseModel):
    panel: int
    #: preview: ready for the user's yes. failed: the run did not work (see reason).
    state: str
    reason: str | None
    title: str
    #: "every day": what the preview card says about how often it refreshes.
    refreshes: str
    #: What the panel would show now. Draw it as a preview card with `Add to Home`.
    blocks: list[Block]
    #: The user's yes names it: send it back with `POST /panels/{panel}/add`.
    token: str
    note: str


class Shown(BaseModel):
    panel: int
    blocks: int


def panel_tools(runner: PanelRunner) -> list[Tool]:  # type: ignore[type-arg]
    def plan(p: MakeParams) -> str:
        return (
            f"Make a panel “{plain_words(p.title, TITLE_CHARS)}” and show it once: "
            f"{plain_words(p.prompt, PROMPT_CHARS)} If you add it, it refreshes "
            f"{EVERY_WORDS[p.every]}."
        )

    @tool(
        name="make_panel",
        description=(
            "Make a panel for the user's Home screen: a small card that shows live numbers, a "
            "list or a short summary, filled by Enzo on a schedule. Use it when the user asks for "
            "a panel, a widget or something to keep an eye on on Home ('make a panel for my "
            "packages'). It fills the panel once and returns a preview with a token: tell the "
            "user in a line what it shows. Nothing is saved or scheduled until the user adds it "
            "from the preview card."
        ),
        activity=lambda p: f"Making a panel: {plain_words(p.title, ACTIVITY_CHARS)}",
        summary=plan,
        asks_after_outside_content=True,
        untrusted_output=True,
        timeout_s=300,
    )
    async def make_panel(p: MakeParams) -> Preview:
        every: Every = p.every
        try:
            made = await runner.make(p.title, p.icon, p.prompt, every, user_zone())
        except PanelRefusedError as exc:
            raise ValueError(str(exc)) from None
        assert made.preview_token is not None  # noqa: S101 - a new panel is a preview
        return Preview(
            panel=made.id,
            state=made.state,
            reason=made.reason,
            title=made.title,
            refreshes=EVERY_WORDS[made.every],
            blocks=made.blocks or [],
            token=made.preview_token,
            note=(
                "Show the user the preview card. It is added to Home only when they say yes on "
                "it; to change the prompt or the interval, make a new preview."
                if made.state == "preview"
                else "The run did not produce a preview: tell the user why, in a line."
            ),
        )

    @tool(
        name="show_panel",
        description=(
            "Only in a panel's own run: fill the panel with its blocks (summary, stat, list, "
            "table, bars, progress, tiles, moves). A list row can carry a sparkline (`spark`, 2 to "
            "24 numbers) and a `change`. The blocks are checked; if one is refused, the "
            "error says which, so fix it and call again. Call it once, last."
        ),
        activity=lambda _p: "Filling the panel",
    )
    async def show_panel(p: ShowParams) -> Shown:
        shown: Any = await runner.show(current_conversation(), [b.model_dump() for b in p.blocks])
        return Shown(panel=shown.id, blocks=len(p.blocks))

    return [make_panel, show_panel]
