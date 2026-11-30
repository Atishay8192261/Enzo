"""Helpers for desktop tests: a brain that reads the window it got back, a router that can see,
and a conversation service wired like the gateway's."""

import json
import re
from collections.abc import AsyncIterator, Sequence
from typing import Any

from enzo.agent.service import ConversationService, ServiceEvent
from enzo.brain import Message, ToolCall
from enzo.brain.config import BrainConfig, BrainsConfig
from enzo.brain.fake import ScriptedBrain
from enzo.brain.models import BrainResponse, ToolChoice, ToolSpec
from enzo.brain.provider import BrainProvider
from enzo.brain.router import Router
from enzo.desktop.session import Desktops
from enzo.desktop.tools import desktop_tools
from enzo.images.store import ImageStore
from enzo.store.repository import Store
from enzo.tools import ToolRegistry
from tests.browser.helpers import PageBrain, results, unfence
from tests.desktop.fakes import FakeDesktop

VISION = {"max_edge": 2576, "patch": 28, "max_patches": 4784, "source": "test"}


def seeing_router(brain: BrainProvider, images: ImageStore | None = None) -> Router:
    """A router over one brain that can see images (a Claude-like vision profile)."""
    config = BrainsConfig.model_validate(
        {
            "brains": {
                "main": {
                    "api": "anthropic",
                    "model": "m",
                    "api_key_env": "KEY",
                    "tier": "balanced",
                    "vision": "claude",
                }
            },
            "vision": {"claude": VISION},
        }
    )

    def build(_: BrainConfig) -> BrainProvider:
        return brain

    return Router(config, build=build, available=lambda _c: True, images=images)


class ScreenBrain(PageBrain):
    """A scripted brain whose steps may read the latest window, like a model choosing a ref.
    It also keeps every request's messages, to check what the brain was shown."""

    def __init__(self, steps: Sequence[Any]) -> None:
        super().__init__(steps)
        self.seen: list[list[Message]] = []

    async def chat(
        self,
        messages: Sequence[Message],
        *,
        tools: Sequence[ToolSpec] = (),
        tool_choice: ToolChoice = "auto",
        max_output_tokens: int,
    ) -> BrainResponse:
        self.seen.append(list(messages))
        self.tool_names = [t.name for t in tools]
        if self._steps:
            step = self._steps.popleft()
            screen = str(latest_screen(messages).get("screen", ""))
            self._script.append(step(screen) if callable(step) else step)
        return await ScriptedBrain.chat(
            self,
            messages,
            tools=tools,
            tool_choice=tool_choice,
            max_output_tokens=max_output_tokens,
        )


def latest_screen(messages: Sequence[Message]) -> dict[str, Any]:
    for result in reversed(results(messages)):
        if result.name.startswith("computer_") and not result.is_error:
            if result.name == "computer_finish":
                continue
            view: dict[str, Any] = json.loads(unfence(result.content))
            return view
    return {}


def ref(screen: str, role: str, name: str) -> str:
    found = re.search(rf'- {role} "{re.escape(name)}"[^\n]*?\[ref=(\w+)\]', screen)
    assert found, f"no {role} {name!r} on the screen:\n{screen}"
    return found[1]


def call(name: str, cid: str, /, **args: Any) -> ToolCall:
    return ToolCall(id=cid, name=name, arguments_json=json.dumps(args))


def calls(*items: ToolCall) -> Message:
    return Message.assistant(tool_calls=items)


def start(
    cid: str = "s1", apps: Sequence[str] = ("Postbox",), task: str = "write to Bob"
) -> Message:
    return calls(call("computer_start", cid, task=task, apps=list(apps)))


def on(role: str, name: str, tool: str, cid: str, **args: Any) -> Any:
    """A step on the element with this role and name in the latest window."""

    def step(messages_or_page: Any) -> Message:
        return calls(call(tool, cid, ref=ref(messages_or_page, role, name), **args))

    return step


def make_service(
    store: Store, brain: BrainProvider, desktops: Desktops, images: ImageStore | None = None
) -> ConversationService:
    registry = ToolRegistry(desktop_tools(desktops, images))
    svc = ConversationService(
        store, seeing_router(brain, images), registry, hooks=[desktops], images=images
    )
    desktops.connect(svc.stop)
    return svc


def make_desktops(fake: FakeDesktop) -> Desktops:
    return Desktops(lambda: fake, visions=[], settle_s=0)


async def drain(stream: AsyncIterator[ServiceEvent]) -> list[ServiceEvent]:
    return [e async for e in stream]
