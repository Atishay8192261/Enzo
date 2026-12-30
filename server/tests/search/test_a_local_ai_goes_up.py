"""What no public source knows goes to a connected account's own search, by itself: the search
fails, so the job goes to a stronger model (ADR 0140), and that model's search covers the web."""

from pathlib import Path

from enzo.agent.service import ConversationService
from enzo.brain import Message
from enzo.brain.companies import Companies
from enzo.brain.config import BrainsConfig
from enzo.brain.fake import ScriptedBrain
from enzo.brain.router import Router
from enzo.search import AccountSearch, OwnSearch, own_search_tool, public_sources
from enzo.store.repository import Store
from enzo.tools import ToolRegistry
from tests.agent.test_a_stronger_model import SAY, calls
from tests.agent.test_local_ai_down import MAC, one, say
from tests.search.answers import Web
from tests.search.test_account import openai_answer

ASKED = calls("web_search", query="quiet keyboard", topic="shopping")


async def test_a_search_for_a_product_is_done_by_the_connected_account(
    store: Store, tmp_path: Path
) -> None:
    found: list[Message | object] = [
        ASKED,
        openai_answer(),
        SAY("The Hush 75. https://reviews.example/keyboards"),
    ]
    brains = {
        "mac": ScriptedBrain([ASKED, SAY("I could not find any.")]),
        "gpt": ScriptedBrain(found),  # type: ignore[arg-type]
    }
    Companies(tmp_path).save(allowed=True)  # the user's one yes, for all chats
    router = Router(
        BrainsConfig.model_validate(
            {
                "brains": {
                    "mac": one("mac", MAC),
                    "gpt": one("gpt") | {"provider": None, "web_search": True},
                }
            }
        ),
        build=lambda c: brains[c.model],
        available=lambda _c: True,
        companies=Companies(tmp_path),
    )
    web = Web()
    async with web.client() as http:
        own = OwnSearch(http, [AccountSearch(router), *public_sources()])
        service = ConversationService(store, router, ToolRegistry([own_search_tool(own)]))
        chat = await store.create_conversation(brain="mac")
        done = (await say(service, chat, "which keyboards are quiet?")).outcome
    print("MSGS", [(m.role, str(m)[:300]) for m in done.messages[-3:]])
    assert done.text.startswith("The Hush 75")
    assert not web.asked  # no public source heard it
    assert "https://reviews.example/keyboards" in str(brains["gpt"].calls[-1].messages)
