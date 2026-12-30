"""The real app wiring: brains use the user's connected key, and key changes apply at once."""

import asyncio
import json
import os
import uuid
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx2
import pytest

from enzo.accounts.service import AccountsService
from enzo.agent.service import ConversationService
from enzo.agent.temporary import TEMPORARY_NEVER
from enzo.brain import AuthError
from enzo.brain.adapters.anthropic_brain import AnthropicBrain
from enzo.brain.config import BrainConfig, load_config
from enzo.brain.router import NoBrainAvailableError, Router
from enzo.brain.tokens import estimate_tokens
from enzo.coding import ProjectError
from enzo.config import Settings
from enzo.connectors.custom import RESERVED
from enzo.connectors.maps import maps_tools
from enzo.evals.scripted import _load_first, call
from enzo.gateway.app import create_app
from enzo.gateway.connections import SERVICES
from enzo.library import KeepDelivered
from enzo.schedule.notify import WAITING_TITLE
from enzo.signin import SignInResume
from enzo.tools.focus import focused
from enzo.workflows.research import Research
from tests.accounts.vaults import file_store
from tests.connectors.fake_maps import client_for, fake_maps
from tests.fakes import fake_key


async def accept(_cfg: BrainConfig, _key: str) -> None:
    return None


def anthropic_key(router: Router) -> str | None:
    brain = router.brain("claude-opus")
    assert isinstance(brain, AnthropicBrain)
    return brain._client.api_key


async def test_a_sign_in_picks_up_the_request_that_waited(database_url: str) -> None:
    """The gateway listens for turns that end on a sign-in hint and for the sign-in itself."""
    app = create_app(Settings(env="test", database_url=database_url))
    async with app.router.lifespan_context(app):
        service = app.state.service
        (resume,) = [h for h in service._hooks if isinstance(h, SignInResume)]
        assert resume.record in service._finished
        # A running reply keeps the gateway on (ADR 0021 #7).
        runner = app.state.background.runner
        assert not runner.busy()
        service._running[uuid.uuid4()] = held = asyncio.create_task(asyncio.sleep(60))
        assert runner.busy()
        service._running.clear()
        held.cancel()


async def test_brains_follow_the_connected_account(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    accounts = AccountsService(load_config(), file_store(tmp_path), accept)
    app = create_app(Settings(env="test", database_url=database_url), accounts=accounts)
    async with app.router.lifespan_context(app):
        service = app.state.service
        assert isinstance(service, ConversationService)
        router = service.router
        with pytest.raises(AuthError, match="run /login anthropic"):
            router.brain("claude-opus")
        await accounts.connect_api_key("anthropic", fake_key("first"))
        assert anthropic_key(router) == fake_key("first")
        await accounts.connect_api_key("anthropic", fake_key("second"))
        assert anthropic_key(router) == fake_key("second")
        accounts.disconnect("anthropic")
        with pytest.raises(AuthError, match="run /login anthropic"):
            router.brain("claude-opus")


async def test_shell_keys_are_ignored_unless_opted_in(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression (#24): a key exported in the shell was used, and billed, while every screen
    said "not connected". The connected account is the only source unless ENZO_USE_ENV_KEYS."""
    monkeypatch.setenv("OPENAI_API_KEY", fake_key("shell"))
    accounts = AccountsService(load_config(), file_store(tmp_path), accept)
    app = create_app(Settings(env="test", database_url=database_url), accounts=accounts)
    async with app.router.lifespan_context(app):
        router = app.state.service.router
        assert not router.available("gpt-sol")
        with pytest.raises(NoBrainAvailableError, match="no model account is connected"):
            router.plan("streaming", affinity="c1")
        assert all(not s.connected for s in accounts.status())


async def test_opted_in_shell_keys_are_used_and_shown(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", fake_key("shell"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    accounts = AccountsService(load_config(), file_store(tmp_path), accept, env=os.environ)
    settings = Settings(env="test", database_url=database_url, use_env_keys=True)
    app = create_app(settings, accounts=accounts)
    async with app.router.lifespan_context(app):
        router = app.state.service.router
        assert router.available("gpt-sol")
        assert router.plan("streaming", affinity="c1").primary == "gpt-sol"
        status = {s.provider: s for s in app.state.accounts.status()}
        assert (status["openai"].connected, status["openai"].method) == (True, "environment")
        assert not status["anthropic"].connected  # what the app says matches what it uses


async def test_reminders_and_waiting_reports_ping_the_phone_with_fixed_words(
    database_url: str, tmp_path: Path
) -> None:
    """ADR 0083: the runner's reminders and the reports' gate both ping the phone, once on."""
    accounts = AccountsService(load_config(), file_store(tmp_path), accept)
    settings = Settings(env="test", database_url=database_url, workspace_dir=tmp_path / "Enzo")
    app = create_app(settings, accounts=accounts)
    pinged: list[str] = []

    def relay(request: httpx2.Request) -> httpx2.Response:
        pinged.append(request.content.decode())
        return httpx2.Response(200)

    async with app.router.lifespan_context(app):
        phone = app.state.phone
        phone._http = httpx2.AsyncClient(transport=httpx2.MockTransport(relay))
        await app.state.background.runner._notify("Enzo reminder", "Call Dana")
        assert pinged == []  # off until the user turns it on
        phone.turn_on()
        await app.state.background.runner._notify("Enzo reminder", "Call Dana")
        await app.state.helpers._notify(WAITING_TITLE, "Helper #1 waits for your approval")
        await app.state.helpers._notify("Enzo: helper", "Helper #1 finished")
    assert pinged == ["Enzo has a reminder", "An approval is waiting", "Enzo has an update"]


async def test_draft_replies_are_off_and_follow_the_brief(
    database_url: str, tmp_path: Path
) -> None:
    """ADR 0082: off until the user turns them on; then they follow the brief, and the run's
    result lists the drafts really saved."""
    accounts = AccountsService(load_config(), file_store(tmp_path), accept)
    settings = Settings(env="test", database_url=database_url, workspace_dir=tmp_path / "Enzo")
    app = create_app(settings, accounts=accounts)
    async with app.router.lifespan_context(app):
        assert app.state.drafts.on() is False
        assert "draft-replies" in app.state.workflows.finishers
        assert app.state.background.briefs._after


async def test_the_app_registers_the_core_tools(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    accounts = AccountsService(load_config(), file_store(tmp_path), accept)
    # Desktop control on, as where there is a screen (ADR 0035); its backend starts on first use.
    settings = Settings(
        env="test", database_url=database_url, workspace_dir=tmp_path / "Enzo", desktop=True
    )
    app = create_app(settings, accounts=accounts)
    async with app.router.lifespan_context(app):
        registry = app.state.service.registry
        names = [s.name for s in registry.specs()]
        # A temporary chat's blocked tools all exist: a renamed one is never let back in (ADR 0065).
        assert {t.name for t in registry.all()} >= TEMPORARY_NEVER
        assert names == [
            "web_search",
            "read_page",
            "list_files",
            "read_file",
            "create_file",
            "edit_file",
            "delete_file",
            "undo_change",
            "remember",
            "forget",
            "search_memory",
            "search_past_chats",
            "remind",
            "schedule_task",
            "finish_task",
            "list_scheduled",
            "cancel_scheduled",
            "create_goal",
            "record_goal_progress",
            "close_goal",
            "list_goals",
            "note_person",
            "find_people",
            "forget_person",
            "remind_birthday",
            "track_item",
            "close_tracked_item",
            "list_tracked_items",
            "run_command",
            "use_skill",
            "read_stored_output",
            "view_image",
            "generate_image",
            "generate_video",
            "media_spending",
            "set_media_limit",
            "transcribe_recording",
            "save_action_items",
            "browser_start",
            "browser_open",
            "browser_click",
            "browser_type",
            "browser_select",
            "browser_scroll",
            "browser_back",
            "browser_read",
            "browser_close",
            "browser_logins",
            "browser_sign_in",
            "browser_ask_sign_in",
            "browser_ask_control",
            "browser_screenshot",
            "computer_start",
            "computer_read",
            "computer_click",
            "computer_type",
            "computer_press",
            "computer_scroll",
            "computer_open_app",
            "computer_finish",
            "computer_look",
            "add_discretion_rule",
            "remove_discretion_rule",
            "list_projects",
            "grant_project",
            "revoke_project",
            "find_code_files",
            "search_code",
            "read_code",
            "edit_code",
            "write_code_file",
            "undo_code_change",
            "run_in_project",
            "git_status",
            "git_diff",
            "git_log",
            "git_commit",
            "watch",
            "enable_watch",
            "list_watches",
            "cancel_watch",
            "set_daily_brief",
            "show_brief",
            "search_notes",
            "save_playbook",
            "keep_idea",
            "list_ideas",
            "close_idea",
            "read_document",
            "create_sheet",
            "create_web_page",
            "keep_in_library",
            "create_document",
            "edit_document",
            "document_outline",
            "export_document",
            "create_deck",
            "edit_deck",
            "list_chats",
            "read_chat",
            "show_card",
            "delegate",
            "stop_helper",
            "run_workflow",
            "stop_workflow",
            "set_draft_replies",
            "save_reply_draft",
            "make_panel",
            "show_panel",
        ]
        # Each brain call offers only the core; the rest load by toolbox (spec §3 step 2, ADR
        # 0040). A new tool lands in a toolbox unless it truly belongs in every call.
        core = focused(registry, [])
        assert [s.name for s in core.specs()] == [
            "web_search",
            "read_page",
            "remember",
            "forget",
            "search_memory",
            "search_past_chats",
            "remind",
            "finish_task",
            "use_skill",
            "read_stored_output",
            "view_image",
            "load_tools",
        ]
        assert estimate_tokens([], core.specs()) < estimate_tokens([], registry.specs()) / 3
        assert {b: len(n) for b, n in registry.toolboxes().items()} == {
            "files": 7,
            "schedule": 7,  # with the daily brief (ADR 0053) and draft replies (ADR 0082)
            "goals": 4,
            "people": 7,
            "media": 6,
            "browser": 14,
            "computer": 9,
            "privacy": 2,
            "code": 14,
            "watches": 4,
            "playbooks": 1,
            "ideas": 3,
            "documents": 11,
            "chats": 2,
            "cards": 1,
            "helpers": 2,
            "workflows": 2,
            "panels": 2,
        }
        # Tools that show the brain an image are left out for a brain that cannot see.
        blind = [s.name for s in registry.specs(vision=False)]
        assert set(names) - set(blind) == {"view_image", "browser_screenshot", "computer_look"}
        # Images are kept in Enzo's private data folder, and the router sends them (ADR 0033).
        assert app.state.service.images is app.state.service.router.images is not None
        # Long results are kept whole outside the context (ADR 0024).
        assert registry.retain is app.state.service.outputs is not None
        gated = [n for n in names if registry.get(n).requires_approval]
        fenced = [n for n in names if registry.get(n).untrusted_output]
        # The brain knows where the user's files are (#41), as the user would type it.
        assert "Enzo folder is" in app.state.service._developer
        assert app.state.service.memory is not None
        assert app.state.service.goals is not None  # open goals come with each message
        # Search by meaning (ADR 0030): one index for memory, past chats and stored texts.
        index = app.state.service.index
        assert index is not None
        assert app.state.service.memory._index is index
        assert index.embedder.state == "off"  # tests never download the model
        assert app.state.background.runner is not None  # reminders are delivered
        # The browser lives as long as a turn: the service tells it when turns end (ADR 0027).
        (browsers, desktops, keep, helpers, *_) = app.state.service._hooks
        # What a reply delivers joins the Library when its turn ends (ADR 0042).
        assert isinstance(keep, KeepDelivered)
        assert keep._library is app.state.service.library is not None
        assert browsers.own_port == settings.port
        # So does a computer task; Esc anywhere stops the whole turn (ADR 0035).
        assert desktops._stop_turn == app.state.service.stop
        # What goes out is checked for private details, with the user's rules (ADR 0029).
        assert app.state.service.discretion is not None
        outward = [n for n in names if registry.get(n).outbound is not None]
        # Helpers shape each chat's turns and close when their chat is stopped (ADR 0028).
        assert app.state.service.planner is helpers is app.state.helpers
        assert (helpers._max, helpers._steps) == (settings.helpers_max, settings.helper_steps)
        # Workflows run their steps as helpers and hear how each goes (ADR 0032).
        flows = app.state.workflows
        assert flows.helpers is helpers
        assert flows in helpers._listeners
        # A research report cites only pages its own steps read, checked in code (ADR 0066).
        assert (list(flows.catalog), type(flows.finishers["deep-research"])) == (
            ["compare-products", "inbox-digest", "check-my-prs", "deep-research", "draft-replies"],
            Research,
        )
        # What the user is called rides with every message; then a workflow's own note.
        assert app.state.service._note_sources == (
            app.state.service.memory.name_note,
            flows.note,
        )
        # Watches check on the runner's clock and never read Enzo's own port (ADR 0031).
        watcher = app.state.background.watcher
        assert watcher in app.state.background.runner._workers
        assert watcher.sources.own_site(f"http://127.0.0.1:{settings.port}/healthz")
        # Voice notes become text with the user's own OpenAI key, as shipped (ADR 0052).
        transport = httpx2.ASGITransport(app=app)
        async with httpx2.AsyncClient(transport=transport, base_url="http://enzo") as http:
            voice_status = (await http.get("/voice")).json()
        assert (voice_status["model"], voice_status["per_minute_usd"]) == ("gpt-transcribe", 0.0045)
    # A task acts on its own: approved first. A browser task is approved once, as a whole.
    # Setting up a watch and turning it on are two separate yeses (spec §9.4, §12.4).
    assert gated == [
        "delete_file",
        "forget",  # deleting memory for good (ADR 0096)
        "schedule_task",
        "forget_person",
        "run_command",  # every command asks with its exact text (ADR 0039)
        # A recording's length and cost first; action items as they will be saved (ADR 0078).
        "transcribe_recording",
        "save_action_items",
        "browser_start",
        "browser_sign_in",  # a saved password, every use (ADR 0093)
        "browser_ask_sign_in",  # details typed on the card, every use (gap 2)
        "browser_ask_control",  # the user drives; answered after hand back (ADR 0111)
        "computer_start",
        "remove_discretion_rule",  # lifting a privacy rule always asks (ADR 0029)
        # A project folder, every change (with its diff), command and commit (ADR 0041).
        "grant_project",
        "edit_code",
        "write_code_file",
        "undo_code_change",
        "run_in_project",
        "git_commit",
        "watch",
        "enable_watch",
        "set_daily_brief",  # it reads the user's email on its own after (ADR 0053)
        "save_playbook",  # the exact file on a card, never for the session (ADR 0050)
    ]
    # Everything that sends text to a third party is checked first (§12.5, ADR 0029).
    assert outward == [
        "web_search",
        "read_page",
        "run_command",
        "generate_image",  # the prompt goes to the image maker (ADR 0045)
        "generate_video",
        "browser_start",
        "browser_open",
        "browser_type",
        "computer_type",
        "run_in_project",
        "create_web_page",  # its pictures load from the web as it opens (ADR 0104)
        "save_reply_draft",  # a draft sits in the user's Gmail (ADR 0082)
    ]
    assert fenced == [
        "web_search",
        "read_page",
        "read_file",
        "search_past_chats",
        "run_command",
        "read_stored_output",
        "transcribe_recording",  # what was said in the recording is outside content
        *(n for n in names if n.startswith("browser_") and n != "browser_close"),
        *(n for n in names if n.startswith("computer_") and n != "computer_finish"),
        "find_code_files",
        "search_code",
        "read_code",
        "run_in_project",
        "git_status",
        "git_diff",
        "git_log",
        "watch",  # what a watch reads is outside content (review L5)
        "enable_watch",
        "list_watches",
        "cancel_watch",
        "show_brief",  # email subjects and event titles are outside content (ADR 0053)
        "search_notes",
        "read_document",  # a document's text is outside content (ADR 0042)
        "document_outline",  # a document's text may come from the web
        "read_chat",  # the words of another chat are data from then
        "make_panel",  # its preview holds what the run read on the web or in mail
    ]


async def test_no_connector_the_user_adds_can_take_a_toolbox_of_enzos(
    database_url: str, tmp_path: Path
) -> None:
    # A user's server named like one of Enzo's toolboxes would put its tools in that toolbox.
    accounts = AccountsService(load_config(), file_store(tmp_path), accept)
    settings = Settings(env="test", database_url=database_url, workspace_dir=tmp_path / "Enzo")
    app = create_app(settings, accounts=accounts)
    async with app.router.lifespan_context(app):
        boxes = {t.toolbox for t in app.state.service.registry.all() if t.toolbox}
    assert {"ideas", "playbooks"} <= boxes
    assert boxes <= RESERVED


async def test_compare_these_links_goes_to_the_compare_products_workflow(
    database_url: str, tmp_path: Path
) -> None:
    """#91: "compare these: <links>" was compared by the main agent (the prompt sent comparisons
    to the compare-prices playbook), never by the workflow. What a model reads now leads there:
    the prompt's rule, the catalog line for the toolbox, and the workflow's own description."""
    accounts = AccountsService(load_config(), file_store(tmp_path), accept)
    settings = Settings(env="test", database_url=database_url, workspace_dir=tmp_path / "Enzo")
    app = create_app(settings, accounts=accounts)
    async with app.router.lifespan_context(app):
        service = app.state.service
        prompt = service._system
        assert '"compare these: <links>", start it with run_workflow' in prompt
        assert "A task one of Enzo's workflows does (below) goes to the workflow instead." in prompt
        # A model that wants run_workflow finds its toolbox in the catalog (as the scripted agent
        # does), and after loading it reads which workflow does this.
        core = focused(service.registry, []).specs()
        wants = call("run_workflow")
        load = _load_first(wants, core).tool_calls[0]
        assert (load.name, json.loads(load.arguments_json)) == (
            "load_tools",
            {"toolboxes": ["workflows"]},
        )
        loaded = {s.name: s for s in focused(service.registry, ["workflows"]).specs()}
        about = loaded["run_workflow"].description
        assert "instead of doing its steps yourself" in about
        assert "- compare-products: Reads each product page you give it" in about
        assert "for “compare these: <links>”" in about


async def test_a_connected_maps_key_gives_maps_tools_from_the_start(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR 0080: Maps is listed at start, like GitHub, in its own "maps" toolbox."""
    server, _ = fake_maps()

    async def check(_key: str) -> None:
        return None

    async def tools_with_fake(key: Callable[[], str | None]) -> list[Any]:
        return await maps_tools(key, connect=lambda: client_for(server))

    monkeypatch.setattr("enzo.gateway.app.maps_tools", tools_with_fake)
    services = {"maps": replace(SERVICES["maps"], check=check)}
    accounts = AccountsService(load_config(), file_store(tmp_path), accept, services=services)
    await accounts.connect_api_key("maps", fake_key("maps"))
    settings = Settings(env="test", database_url=database_url, workspace_dir=tmp_path / "Enzo")
    app = create_app(settings, accounts=accounts)
    async with app.router.lifespan_context(app):
        found = app.state.service.registry.get("maps_search_places")
    assert found is not None
    assert found.toolbox == "maps"
    assert found.unstored == "Google Maps"


async def test_the_running_app_says_the_enzo_folder_needs_no_grant(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))  # a Mac's temporary folder is in a system folder
    work = tmp_path / "Enzo"
    settings = Settings(env="test", database_url=database_url, workspace_dir=work)
    accounts = AccountsService(load_config(), file_store(tmp_path), accept)
    app = create_app(settings, accounts=accounts)
    async with app.router.lifespan_context(app):
        work.mkdir(exist_ok=True)
        with pytest.raises(ProjectError, match=r"needs no grant.*files toolbox"):
            app.state.projects.check(str(work))
