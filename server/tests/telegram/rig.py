"""A Telegram bridge on a real database and a scripted brain, talking to the fake Bot API."""

import asyncio
import re
import time
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx2

from enzo.agent.service import ConversationService
from enzo.brain import Message
from enzo.brain.config import BrainConfig
from enzo.brain.fake import ScriptedBrain
from enzo.brain.provider import BrainProvider
from enzo.brain.router import Router
from enzo.images import ImageStore
from enzo.memory import Memory
from enzo.privacy import Discretion, Rules
from enzo.store.repository import Store
from enzo.telegram import Telegram, TelegramStore
from enzo.tools.files import file_tools
from enzo.tools.registry import ToolRegistry
from enzo.tools.shell import shell_tools
from tests.agent import tools as t
from tests.fakes import fake_key
from tests.gateway.test_images import config
from tests.telegram.fake_bot_api import OWNER, FakeBotApi

TOKEN = f"7000001:{fake_key('telegram')}"


@dataclass
class Rig:
    fake: FakeBotApi
    bridge: Telegram
    service: ConversationService
    brain: ScriptedBrain
    memory: Memory
    #: The token the accounts hold now (None: signed out).
    token: list[str | None]
    http: httpx2.AsyncClient

    def again(self) -> Telegram:
        """A new bridge on the same database: Enzo restarted."""
        return Telegram(
            self.service,
            TelegramStore(self.service.store.engine),
            lambda: self.token[0],
            self.http,
            base="http://telegram.test",
            poll_s=1,
            spacing=(0.0, 0.0),
            backoff_max_s=0.05,
        )


@asynccontextmanager
async def rig(
    store: Store,
    tmp_path: Path,
    script: Sequence[Message] = (),
    *,
    token: str = TOKEN,
) -> AsyncIterator[Rig]:
    fake = FakeBotApi(TOKEN)
    brain = ScriptedBrain(script)

    def build(_c: BrainConfig) -> BrainProvider:
        return brain

    images = ImageStore(tmp_path / "images")
    router = Router(config(), build=build, available=lambda _c: True, images=images)
    memory = Memory(store.engine, tmp_path / "Enzo")
    registry = ToolRegistry(
        [*t.registry().all(), *file_tools(tmp_path / "Enzo"), *shell_tools(tmp_path / "Enzo")]
    )
    service = ConversationService(
        store,
        router,
        registry,
        memory=memory,
        discretion=Discretion(Rules(store.engine), memory),
        images=images,
        workspace=tmp_path / "Enzo",
    )
    async with fake.client() as http:
        r = Rig(fake, None, service, brain, memory, [token], http)  # type: ignore[arg-type]
        r.bridge = r.again()
        r.bridge.start()
        try:
            yield r
        finally:
            await r.bridge.close()


async def until(check: Callable[[], object], wait_s: float = 8.0) -> None:
    deadline = time.monotonic() + wait_s
    while not check():
        if time.monotonic() > deadline:
            msg = "timed out waiting"
            raise AssertionError(msg)
        await asyncio.sleep(0.02)


async def settled(r: Rig) -> None:
    """Every update served so far is read and handled."""
    await until(lambda: r.bridge.bot is not None and r.fake.confirmed >= _last(r) + 1)
    await r.bridge.settle()


def _last(r: Rig) -> int:
    return max((u["update_id"] for u in r.fake.updates), default=-1)


def code_in(text: str) -> str:
    found = re.search(r"/telegram pair (\d{6})", text)
    assert found, text
    return found.group(1)


async def paired(r: Rig, timezone: str = "Europe/Berlin") -> None:
    r.fake.says(OWNER, "/start")
    await settled(r)
    await r.bridge.pair(code_in(r.fake.texts(OWNER["id"])[-1]), timezone)
