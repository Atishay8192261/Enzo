"""What chats cost in input tokens, before and after old tool results stop being repeated (#92).

Three chats a user really has, played through the real prompt builder (the system prompt, the
install note, the tools each call offers, ``ContextWindow.view``), counted the way Enzo counts an
OpenAI prompt. Every brain call sends the whole prompt again, so each call's count is summed.
"Before" repeats every tool result, and GitHub's JSON twice, as Enzo did until #92.

Run with ``-s`` to print the table. The numbers are pinned loosely: a change that makes these chats
cost more again fails here.
"""

import json
from collections.abc import Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from enzo.accounts.service import AccountsService
from enzo.brain.config import load_config
from enzo.brain.models import Message, NativePart, ToolCall, ToolResult
from enzo.brain.tokens import estimate_tokens
from enzo.compaction import ContextWindow
from enzo.config import Settings
from enzo.connectors.github import github_server
from enzo.connectors.mcp import McpConnector, McpResult
from enzo.desktop.session import ScreenView
from enzo.gateway.app import create_app
from enzo.tools.fence import fence
from enzo.tools.focus import focused
from enzo.tools.registry import ToolRegistry
from enzo.tools.stored import OutputStore
from enzo.tools.web import Page, SearchHit, SearchResults
from tests.accounts.vaults import file_store
from tests.connectors.fake_github import client_for, fake_github

CHARS_PER_TOKEN = load_config().context.chars_per_token["openai"]
#: Claude's thinking with a step (Opus/Sonnet 5.5 send it back), about 300 tokens.
THINKING = {"type": "thinking", "thinking": "Weighing the next step. " * 40, "signature": "s" * 200}


async def _accept(*_: object) -> None:
    return None


@dataclass
class Chat:
    """A chat played step by step; every brain call's prompt is counted."""

    system: str
    developer: str
    registry: ToolRegistry
    window: ContextWindow
    claude: bool = False
    messages: list[Message] = field(default_factory=list)
    loaded: list[str] = field(default_factory=list)
    calls: list[int] = field(default_factory=list)
    _ids: Iterator[int] = field(default_factory=lambda: iter(range(1, 10_000)))

    def _ask(self) -> None:
        prompt = [Message.system(self.system), Message.system(self.developer), *self.messages]
        specs = focused(self.registry, self.loaded).specs()
        view = self.window.view(prompt)
        self.calls.append(estimate_tokens(view, specs, chars_per_token=CHARS_PER_TOKEN))

    def user(self, text: str) -> None:
        self.messages.append(Message.user(text))

    def say(self, text: str) -> None:
        self._ask()
        self.messages.append(Message.assistant(text))

    def step(self, name: str, args: dict[str, Any], result: str) -> None:
        self._ask()
        cid = f"call_{next(self._ids)}"
        call = ToolCall(id=cid, name=name, arguments_json=json.dumps(args))
        parts: tuple[Any, ...] = (call,)
        if self.claude:
            use = {"type": "tool_use", "id": cid, "name": name, "input": args}
            parts = (NativePart(provider="anthropic", payload={"content": [THINKING, use]}), call)
        self.messages.append(Message(role="assistant", parts=parts))
        tool = self.registry.get(name)
        content = fence(result, source=name) if tool and tool.untrusted_output else result
        self.messages.append(Message.tool(ToolResult(call_id=cid, name=name, content=content)))
        if name == "load_tools":
            self.loaded += args["toolboxes"]

    @property
    def total(self) -> int:
        return sum(self.calls)


def page(n: int) -> str:
    """A product page as read_page returns it: 12,000 characters of text (its default)."""
    words = f"Kettle model {n}: 1.7 litre, stainless steel, 3 kW, keep-warm, price £{30 + n}. "
    text = (words * 200)[:12_000]
    url = f"https://shop.example/kettle-{n}"
    return Page(url=url, title=f"Kettle {n}", text=text, truncated=True).model_dump_json()


def screen(n: int) -> str:
    """A Notes window as computer steps return it: about 9,000 characters of elements."""
    rows = "".join(f'- text "Note line {i} of step {n}" [ref=c{i}]\n' for i in range(220))
    return ScreenView(
        app="Notes", window="Groceries", screen=rows, truncated=False
    ).model_dump_json()


def search() -> str:
    hits = [
        SearchHit(title=f"Result {i}", url=f"https://news.example/{i}", snippet="Tide times " * 40)
        for i in range(8)
    ]
    return SearchResults(query="tide times", results=hits).model_dump_json()


def branches(*, twice: bool) -> str:
    listed = [{"name": f"feature-{i}", "commit": {"sha": f"{i:040x}"}} for i in range(30)]
    text = json.dumps(listed)
    return McpResult(text=text, data=listed if twice else None).model_dump_json()


def compare_pages(chat: Chat, _before: bool) -> None:
    """The main agent compares three product pages itself, then two follow-ups."""
    chat.user("compare these: https://shop.example/kettle-1 kettle-2 kettle-3")
    for n in (1, 2, 3):
        chat.step("read_page", {"url": f"https://shop.example/kettle-{n}"}, page(n))
    chat.say("Kettle 1 is cheapest; all three keep warm.")
    chat.user("which one boils fastest?")
    chat.say("All three are 3 kW, so about the same.")
    chat.user("thanks")
    chat.say("Glad to help.")


def desktop_task(chat: Chat, _before: bool) -> None:
    """A desktop task of ten steps in Notes, then two follow-ups."""
    chat.user("tidy my Groceries note: sort it and remove duplicates")
    chat.step("load_tools", {"toolboxes": ["computer"]}, '{"loaded":["computer"],"tools":[]}')
    chat.step("computer_start", {"task": "Tidy the note", "apps": ["Notes"]}, screen(0))
    for n in range(1, 10):
        chat.step("computer_click", {"ref": f"c{n}"}, screen(n))
    chat.say("Sorted and removed 3 duplicates.")
    chat.user("did it save?")
    chat.say("Yes, Notes saves as you type.")
    chat.user("thanks")
    chat.say("Anytime.")


def ten_messages(chat: Chat, before: bool) -> None:
    """Ten messages: a search, a page, a memory, GitHub branches, and small talk."""
    chat.user("hi")
    chat.say("Hi! What can I do?")
    chat.user("when is high tide in Brighton today?")
    chat.step("web_search", {"query": "Brighton high tide today"}, search())
    chat.say("High tide is at 14:05.")
    chat.user("read the kettle page for me")
    chat.step("read_page", {"url": "https://shop.example/kettle-1"}, page(1))
    chat.say("It is a 1.7 litre kettle for £31.")
    chat.user("remember I like quiet kettles")
    chat.step("remember", {"text": "Likes quiet kettles"}, '{"id":7,"saved":true}')
    chat.say("Noted.")
    chat.user("list the branches of my repo")
    chat.step("load_tools", {"toolboxes": ["github"]}, '{"loaded":["github"],"tools":[]}')
    chat.step("github_list_branches", {"owner": "me", "repo": "app"}, branches(twice=before))
    chat.say("30 branches, feature-0 to feature-29.")
    for words in ("ok", "what's 12 x 7?", "and halved?", "thanks", "bye"):
        chat.user(words)
        chat.say("Sure.")


SCENARIOS = {
    "compare 3 pages": compare_pages,
    "desktop, 10 steps": desktop_task,
    "10-message chat": ten_messages,
}
#: Tokens in, summed over every brain call: (before, after), first measured on 2026-12-03 (#92) and
#: measured again on 2026-12-17: the tools added since (memory, people, vault, quiet, cards that ask
#: after outside content) grew every prompt by about 4%, while the cut stayed the same.
#: And on 2026-12-30: at most once, accounts not connected and the facts that always come added
#: about 3%. Until then the length of the test's own folder counted too: it failed only on a Mac.
#: After must stay at or under these; before is checked to show the comparison still measures.
#: Claude's desktop task saves least: its thinking binds every earlier view within a turn, so
#: views go only once the turn ends. Server-side context editing was measured and is not used: with
#: prompt caching it costs more than it saves (ADR 0024 #15).
PINNED = {
    ("compare 3 pages", "openai"): (131_087, 106_415),
    ("desktop, 10 steps", "openai"): (477_092, 258_362),
    ("10-message chat", "openai"): (279_467, 212_468),
    ("compare 3 pages", "claude"): (136_151, 109_791),
    ("desktop, 10 steps", "claude"): (514_228, 439_326),
    ("10-message chat", "claude"): (298_873, 220_063),
}


@asynccontextmanager
async def real_app(database_url: str, tmp_path: Path):  # type: ignore[no-untyped-def]
    accounts = AccountsService(load_config(), file_store(tmp_path), _accept)
    settings = Settings(
        env="test", database_url=database_url, workspace_dir=tmp_path / "Enzo", desktop=True
    )
    app = create_app(settings, accounts=accounts)
    async with app.router.lifespan_context(app):
        yield app


async def measure(database_url: str, home: Path) -> dict[tuple[str, str], tuple[int, int]]:
    """Tokens in, (before, after), for each chat and provider. ``home`` holds their folder."""
    measured: dict[tuple[str, str], tuple[int, int]] = {}
    async with real_app(database_url, home) as app:
        service = app.state.service
        # The prompt names the folder several times: one path everywhere, or a Mac counts more.
        system, developer = (
            t.replace(str(home), "/Users/you") for t in (service._system, service._developer)
        )
        registry: ToolRegistry = service.registry

        server, _ = fake_github()
        hub = McpConnector(github_server(), lambda: client_for(server))
        for t in await hub.tools():
            registry.register(t)
        store = OutputStore(
            home / "stored",
            tool_inline_chars=20_000,
            paste_inline_chars=100_000,
            excerpt_chars=4_000,
        )
        for name, play in SCENARIOS.items():
            for who in ("openai", "claude"):
                totals = []
                for old in (True, False):
                    window = ContextWindow(
                        service.router,
                        service.counter,
                        store=None if old else store,
                        tools=registry.all(),
                    )
                    chat = Chat(system, developer, registry, window, claude=who == "claude")
                    play(chat, old)
                    totals.append(chat.total)
                measured[name, who] = (totals[0], totals[1])
    return measured


async def test_old_tool_results_are_not_paid_for_again(database_url: str, tmp_path: Path) -> None:
    measured = await measure(database_url, tmp_path)
    print("\nTokens in, every brain call summed (OpenAI count):")
    for (name, who), (before, after) in measured.items():
        cut = 100 * (before - after) // before
        print(f"  {name:<20} {who:<7} before {before:>9,}  after {after:>9,}  -{cut}%")
    for key, (before, after) in measured.items():
        pinned_before, pinned_after = PINNED[key]
        assert after <= pinned_after * 1.05, (key, measured[key])
        assert before >= pinned_before * 0.95, (key, measured[key])


async def test_the_count_is_the_same_on_every_computer(database_url: str, tmp_path: Path) -> None:
    """The prompt names the user's folder, and a Mac's temporary folders have far longer paths."""
    short, long = tmp_path / "a", tmp_path / "a-mac-has-longer-paths" / ("x" * 60)
    assert await measure(database_url, short) == await measure(database_url, long)
