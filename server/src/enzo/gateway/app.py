"""The agent gateway: auth, health, brains, and the route groups (spec §2.3, §3)."""

import asyncio
import functools
import logging
import os
import secrets
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from importlib import resources
from pathlib import Path
from typing import Annotated, Any, Literal

import httpx2
from fastapi import Cookie, Depends, FastAPI, Header, HTTPException, Request, params, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy.exc import DBAPIError
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

from enzo import __version__, auto_backup, disk
from enzo.about import About
from enzo.accounts import shipped
from enzo.accounts.chatgpt import host_id
from enzo.accounts.google import GoogleClient
from enzo.accounts.service import AccountsService
from enzo.agent.prompt import install_note
from enzo.agent.service import ConversationService, typed_zone
from enzo.agent.temporary import TemporaryChats
from enzo.agent.toolset import core_tools
from enzo.awake import Awake
from enzo.boxes.manager import Boxes
from enzo.brain.config import BrainsConfig, Tier, load_config
from enzo.brain.factory import build_brain, has_key
from enzo.brain.router import CallRecord, Router
from enzo.brief import Brief, Briefs, brief_tools
from enzo.brief.drafts import DraftReplies, after_brief, draft_tools, finisher
from enzo.browser.held import HeldSignIns
from enzo.browser.reader import PageRenderer
from enzo.browser.session import Browsers, has_display
from enzo.browser.tools import browser_tools
from enzo.bundled_db import Watch
from enzo.coding import ProjectChanges, Projects, code_tools
from enzo.config import Settings
from enzo.connectors.again import KEEPS_TRYING, TryAgain, busy, why_not
from enzo.connectors.custom import RESERVED, CustomServers
from enzo.connectors.gh import gh_tools
from enzo.connectors.github import github_tools
from enzo.connectors.google import GoogleConnectors
from enzo.connectors.maps import maps_tools
from enzo.context import current_conversation, turn_var
from enzo.desktop import backend as desktop_backend
from enzo.desktop.overlay import Overlay
from enzo.desktop.session import Desktops
from enzo.desktop.tools import desktop_tools
from enzo.documents.office import office_tools
from enzo.documents.tools import document_tools
from enzo.gateway.about import about_routes
from enzo.gateway.approvals import approval_routes
from enzo.gateway.browser_control import browser_control_routes
from enzo.gateway.browser_preview import browser_preview_routes
from enzo.gateway.chat_search import search_routes
from enzo.gateway.chatgpt import LOOPBACK, RedactAuthQuery, chatgpt_routes
from enzo.gateway.connections import build_accounts, connection_routes
from enzo.gateway.conversations import ServiceDep, conversation_routes
from enzo.gateway.custom_connectors import (
    UserConnectors,
    custom_connector_routes,
    mcp_sign_in_routes,
)
from enzo.gateway.demo import DemoLimits, kept_in_demo
from enzo.gateway.drafts import draft_routes
from enzo.gateway.export import export_routes
from enzo.gateway.feed import feed_routes
from enzo.gateway.files import file_routes
from enzo.gateway.firstrun import setup_routes
from enzo.gateway.github import github_routes
from enzo.gateway.goals import goal_routes
from enzo.gateway.google import google_routes
from enzo.gateway.headers import SecurityHeaders
from enzo.gateway.helpers import helper_routes
from enzo.gateway.home import home_routes
from enzo.gateway.ideas import idea_routes
from enzo.gateway.images import image_routes
from enzo.gateway.library import library_routes
from enzo.gateway.logins import login_routes
from enzo.gateway.media import build_media, media_routes
from enzo.gateway.memory import memory_routes
from enzo.gateway.note_folders import note_routes
from enzo.gateway.origin import SameSiteOnly
from enzo.gateway.panels import panel_routes
from enzo.gateway.people import people_routes
from enzo.gateway.persona import persona_routes
from enzo.gateway.phone import phone_routes
from enzo.gateway.playbooks import playbook_routes
from enzo.gateway.privacy import privacy_routes
from enzo.gateway.projects import project_routes
from enzo.gateway.quiet import quiet_routes
from enzo.gateway.same_user import SameUserSignIns
from enzo.gateway.scheduled import scheduled_routes
from enzo.gateway.spending import spending_routes
from enzo.gateway.tavily import tavily_routes
from enzo.gateway.updates import update_routes, working_route
from enzo.gateway.voice import build_voice, voice_routes
from enzo.gateway.watches import watch_routes
from enzo.gateway.web_sign_in import WebSessions, set_session_cookie, web_sign_in_routes
from enzo.gateway.workflows import workflow_routes
from enzo.goals import Goals
from enzo.home import connect
from enzo.home.connect import ConnectNotes
from enzo.home.deadlines import Deadlines
from enzo.home.weather import Weather
from enzo.hooks.mailbox import Mailbox
from enzo.hooks.sources import Sources
from enzo.hooks.store import Hooks
from enzo.hooks.tools import watch_tools
from enzo.hooks.watcher import Watcher
from enzo.ideas import Ideas
from enzo.ideas.tools import idea_tools
from enzo.images.store import ImageStore
from enzo.images.tools import image_tools
from enzo.library import KeepDelivered, Library
from enzo.logins import FILE as LOGINS_FILE
from enzo.logins import LoginVault
from enzo.media.tools import media_tools
from enzo.memory import Memory
from enzo.memory.sensitive import KeepOut
from enzo.notes.store import Notes
from enzo.notes.tools import notes_tools
from enzo.panels.runner import PanelRunner
from enzo.panels.store import Panels
from enzo.panels.tools import panel_tools
from enzo.paths import data_dir, state_dir
from enzo.people import People, Tracked
from enzo.persona import Persona
from enzo.phone import Phone, kind_of
from enzo.privacy import Discretion, Rules, privacy_tools
from enzo.quiet import QuietHours
from enzo.recordings import recording_tools
from enzo.schedule import Background, Bus, Event, FinishedTasks, Runner, Schedule
from enzo.schedule.notify import Notify, desktop, silent
from enzo.schedule.tasks import TaskRunner
from enzo.search import AccountSearch, OwnSearch, public_sources
from enzo.semantic import LocalEmbedder, Off, SemanticIndex
from enzo.signin import SignInResume
from enzo.skills.learn import Coach
from enzo.skills.user import Playbooks, playbook_tools
from enzo.spending_limit import SpendingLimit
from enzo.store.repository import Store
from enzo.subagents import HelperStore, Subagents, subagent_tools
from enzo.tools.cards import card_tools
from enzo.tools.chats import chat_tools
from enzo.tools.focus import in_toolbox
from enzo.tools.pinned import public_client
from enzo.tools.registry import Tool, ToolRegistry
from enzo.tools.stored import OutputStore, stored_tools
from enzo.workflows import BUILT_IN, Workflows, WorkflowStore, workflow_tools
from enzo.workflows.builtin import DEEP_RESEARCH, DRAFT_REPLIES
from enzo.workflows.research import Research

log = logging.getLogger("enzo.gateway")


class Health(BaseModel):
    """Liveness payload. Clients use it to confirm they reached a compatible gateway."""

    status: Literal["ok"]
    version: str
    env: str


class BrainOut(BaseModel):
    name: str
    provider: str
    model: str
    priced: bool
    tier: Tier
    recommended: bool
    note: str | None
    #: The provider is connected (or has an environment key), so this brain can answer now.
    available: bool
    #: It can see images (its vision profile in brains.toml, ADR 0033).
    vision: bool = False


def create_app(  # noqa: PLR0913 - the parts a test or the installed gateway injects, keyword-only
    settings: Settings | None = None,
    *,
    service: ConversationService | None = None,
    accounts: AccountsService | None = None,
    background: Background | None = None,
    helpers: Subagents | None = None,
    workflows: Workflows | None = None,
    on_idle: Callable[[], None] | None = None,
    web_sessions: Path | None = None,
) -> FastAPI:
    """Build the gateway. Tests inject a service; otherwise the real one is built at startup.

    ``on_idle``: called when no reminder is left to deliver (an installed gateway that was kept
    running for reminders may then stop).
    ``web_sessions``: the file that keeps the web app's sign-ins across restarts; None keeps them
    in memory (tests, ``enzo-server``).
    """
    cfg = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if service is not None:
            app.state.service = service
            if background is not None:
                app.state.background = background
            if helpers is not None:
                app.state.helpers = helpers
            if workflows is not None:
                app.state.workflows = workflows
            yield
            return
        async with _running(app, cfg, accounts, on_idle):
            yield

    # No /docs or /redoc: they load scripts from a CDN on the gateway's own address.
    app = FastAPI(
        title="Enzo Gateway",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
    )
    if cfg.demo:
        # One visitor's Enzo in the hosted demo (ADR 0103): sees paths with /api stripped.
        app.add_middleware(DemoLimits)
    # Sign-in links reach the browser on a command line any local user can read (M11).
    app.add_middleware(SameUserSignIns)
    # The web app calls /api/…: in development Vite strips the prefix, here the gateway does.
    app.add_middleware(StripApiPrefix)
    # Details typed on a one-time sign-in card wait here for the browser step (gap 2).
    app.state.held_sign_ins = HeldSignIns()
    if service is not None:
        app.state.service = service  # available even when the ASGI server skips lifespan
    if background is not None:
        app.state.background = background
    if helpers is not None:
        app.state.helpers = helpers
    if workflows is not None:
        app.state.workflows = workflows
    if accounts is not None:
        app.state.accounts = accounts
    _failures(app)

    sessions = (
        WebSessions(cfg.api_token.get_secret_value(), web_sessions)
        if cfg.api_token is not None
        else None
    )

    def authorized(
        response: Response,
        authorization: Annotated[str | None, Header()] = None,
        enzo_session: Annotated[str | None, Cookie()] = None,
    ) -> None:
        """The bearer token (programs) or the session cookie ``/auth/web`` sets (the web app).

        The cookie holds a session secret, never the token (ADR 0097 decision 7).
        """
        if cfg.api_token is None or sessions is None:
            return
        expected = f"Bearer {cfg.api_token.get_secret_value()}"
        if authorization is not None and secrets.compare_digest(
            authorization.encode(), expected.encode()
        ):
            return
        seen = sessions.check(enzo_session)
        if enzo_session is not None and seen != "no":
            if seen == "renewed":  # the browser keeps the cookie as long as the session lasts
                set_session_cookie(response, enzo_session)
            return
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing or wrong token")

    auth = Depends(authorized)

    @app.get("/healthz")
    def healthz() -> Health:
        return Health(status="ok", version=__version__, env=cfg.env)

    @app.get("/brains", dependencies=[auth])
    def brains(s: ServiceDep) -> list[BrainOut]:
        router = s.router
        return [
            BrainOut(
                name=n,
                provider=b.provider_name,
                model=b.model,
                priced=b.pricing is not None,
                tier=b.tier,
                recommended=b.recommended,
                note=b.note,
                available=router.available(n),
                vision=router.config.sees(n),
            )
            for n, b in router.config.brains.items()
        ]

    _include_routes(app, auth, cfg)
    if sessions is not None:
        app.include_router(web_sign_in_routes(auth, sessions))
    _finish(app, cfg)
    return app


def _logins(app: FastAPI, cfg: Settings) -> LoginVault:
    """Sign-in details under the user's own passphrase, locked after every start (ADR 0093)."""
    app.state.logins = vault = LoginVault(cfg.config_dir / LOGINS_FILE)
    return vault


def _held(app: FastAPI) -> HeldSignIns:
    """Details typed on a one-time sign-in card, in memory until the step uses them: the same
    place the card's login answer puts them (set in ``create_app``)."""
    held: HeldSignIns = app.state.held_sign_ins
    return held


def _include_routes(app: FastAPI, auth: params.Depends, cfg: Settings) -> None:
    """The route groups, each behind the token."""
    app.include_router(search_routes(auth))  # before /conversations/{id}
    app.include_router(browser_preview_routes(auth))  # before /conversations/{id}
    app.include_router(browser_control_routes(auth, demo=cfg.demo))  # ADR 0111
    app.include_router(conversation_routes(auth))
    app.include_router(approval_routes(auth))
    app.include_router(playbook_routes(auth))
    app.include_router(about_routes(auth))
    app.include_router(persona_routes(auth))
    app.include_router(image_routes(auth))
    app.include_router(media_routes(auth))
    app.include_router(file_routes(auth))
    app.include_router(library_routes(auth))
    app.include_router(export_routes(auth))
    app.include_router(memory_routes(auth))
    app.include_router(privacy_routes(auth))
    app.include_router(project_routes(auth))
    app.include_router(note_routes(auth))
    app.include_router(goal_routes(auth))
    app.include_router(idea_routes(auth))
    app.include_router(people_routes(auth))
    app.include_router(scheduled_routes(auth))
    app.include_router(helper_routes(auth))
    app.include_router(watch_routes(auth))
    app.include_router(workflow_routes(auth))
    app.include_router(connection_routes(auth))
    app.include_router(custom_connector_routes(auth))
    app.include_router(mcp_sign_in_routes())
    app.include_router(chatgpt_routes(auth, cfg.port))
    app.include_router(google_routes(auth, cfg.port))
    app.include_router(github_routes(auth, cfg.port))
    app.include_router(tavily_routes(auth, cfg.port))
    app.include_router(setup_routes(auth, cfg))
    app.include_router(feed_routes(auth, cfg))
    app.include_router(home_routes(auth, cfg))
    app.include_router(panel_routes(auth))
    app.include_router(quiet_routes(auth))
    app.include_router(phone_routes(auth))
    app.include_router(login_routes(auth))
    app.include_router(draft_routes(auth))
    app.include_router(spending_routes(auth))
    app.include_router(voice_routes(auth))
    app.include_router(update_routes(auth, cfg))
    app.include_router(working_route(auth))


def _own_search(web: httpx2.AsyncClient, router: Router, store: Store) -> OwnSearch:
    """Enzo's own search (ADR 0128): the chat's AI account, then the public sources."""

    async def save(calls: Sequence[CallRecord]) -> None:
        if (chat := current_conversation()) is not None:
            await store.add_brain_calls(chat, calls, turn_var.get())

    return OwnSearch(web, [AccountSearch(router, save), *public_sources()])


@asynccontextmanager
async def _running(  # noqa: PLR0915 - the gateway's parts, started in order and stopped in reverse
    app: FastAPI,
    cfg: Settings,
    accounts: AccountsService | None,
    on_idle: Callable[[], None] | None,
) -> AsyncIterator[None]:
    """Everything a real gateway runs: the store, brains, tools, connectors and reminders."""
    store = Store.from_url(cfg.database_url)
    config = load_config(cfg.brains_config)
    # One client for tools and sign-in: no automatic redirects (read_page checks every hop).
    http = httpx2.AsyncClient(timeout=httpx2.Timeout(20.0), follow_redirects=False)
    # Outside pages (read_page, watches): connects go only to addresses just checked (M2).
    web = public_client(20.0)
    # Images the user attaches, and screenshots, kept private with where each came from (ADR 0033).
    images = ImageStore(data_dir() / "images")
    acct, google, router = _accounts_and_brains(cfg, config, accounts, http, images)
    app.state.accounts = acct
    outputs, index = _context_stores(store, config, cfg)
    app.state.keep_out = keep_out = KeepOut(cfg.config_dir)
    memory, schedule, goals, people, tracked, discretion = _records(store, cfg, index, keep_out)
    await memory.renew_file()
    await people.renew_file()
    # Reminders and reports: a desktop notification, and a ping on the phone that says only
    # what kind of thing it is, once the user turned that on (ADR 0083).
    notify = here = desktop if cfg.notify else silent
    app.state.phone = phone = Phone(cfg.config_dir, acct.vault, http)
    reminders = phone.alongside(notify, lambda _title: "reminder")
    runner = Runner(schedule, Bus(), notify=reminders, on_idle=on_idle)
    # Reports Enzo makes on its own wait out the user's quiet hours; reminders do not.
    reports = _quiet(app, cfg, store, runner, phone.alongside(notify, kind_of))
    finished = FinishedTasks()
    # Enzo's own browser profile, in its private data folder (ADR 0027). A card in the middle of
    # a browser or desktop task is a notification on this computer only (#87).
    app.state.browsers = browsers = _browsers(cfg, here)
    # The user's own desktop apps, one approved task at a time (ADR 0035).
    desktops = _desktops(cfg, config, notify, here)
    every = [
        *core_tools(
            workspace=cfg.workspace_dir,
            memory=memory,
            schedule=schedule,
            finished=finished,
            goals=goals,
            people=people,
            tracked=tracked,
            http=web,
            tavily_key=lambda: acct.api_key("tavily"),
            tavily_account=acct.tavily_search,
            on_set=runner.poke,
            index=index,
            private=(cfg.config_dir,),
            own_search=_own_search(web, router, store) if cfg.search == "own" else None,
            render=PageRenderer(web, executable=cfg.browser_path).render,
        ),
        *stored_tools(outputs),
        *image_tools(images),
        *_media_tools(app, store, config, acct, cfg, images),
        # Recordings to transcripts and action items, with the same key (ADR 0078).
        *in_toolbox(
            "media",
            recording_tools(
                cfg.workspace_dir,
                app.state.voice,
                tracked,
                schedule,
                private=(cfg.config_dir,),
                on_set=runner.poke,
                kept=Library(store.engine, cfg.workspace_dir).paths,
            ),
        ),
        *in_toolbox(
            "browser",
            browser_tools(browsers, images, _logins(app, cfg), _held(app), control=not cfg.demo),
        ),
        *in_toolbox("computer", desktop_tools(desktops, images) if desktops else ()),
        *in_toolbox("privacy", privacy_tools(discretion.rules)),
        # The user's own code projects, each folder granted once (ADR 0041).
        *in_toolbox(
            "code",
            code_tools(
                _projects(app, store, cfg),
                changes=ProjectChanges(data_dir() / "projects"),
                private=(cfg.config_dir,),
            ),
        ),
    ]
    # A visitor's Enzo in the hosted demo keeps to its own folders (ADR 0103).
    tools = ToolRegistry(every, retain=outputs, keep=kept_in_demo if cfg.demo else None)
    app.state.background, watcher = _background(
        store,
        web,
        tools,
        runner,
        cfg,
        reports,
        goals=goals,
        people=people,
        tracked=tracked,
        stored=outputs.root,
        images=images,
    )
    app.state.deadlines = deadlines = Deadlines(watcher.sources)
    # Home's weather panel asks Open-Meteo, only once the user shared a location (ADR 0101).
    app.state.weather = Weather(web)
    if (briefs := app.state.background.briefs) is not None:
        briefs.then(lambda _job: _refresh(deadlines))  # the cards are read again with each brief
    app.state.service = service = ConversationService(
        store,
        router,
        tools,
        developer=install_note(cfg.workspace_dir),
        memory=memory,
        goals=goals,
        people=people,
        tracked=tracked,
        index=index,
        outputs=outputs,
        hooks=[browsers, *([desktops] if desktops else [])],
        discretion=discretion,
        images=images,
        workspace=cfg.workspace_dir,
        limit=SpendingLimit(store.engine, cfg.config_dir / "spending.json"),
    )
    service.add_notes(memory.name_note)  # what the user is called, with every message
    _surfaces(app, service, store, cfg, images)
    if desktops:
        desktops.connect(service.stop)  # Esc anywhere stops the turn, not only the task
    service.on_change = lambda chat: runner.bus.publish(  # every window shows the same line
        Event("chat", {"conversation_id": str(chat)})
    )
    app.state.helpers = helpers = _helpers(cfg, service, runner.bus, reports)
    # Workflows: plans in code, each step a helper with its own tools (ADR 0032).
    app.state.workflows = flows = _workflows(store, helpers, schedule, tools, runner.bus, reports)
    app.state.drafts = _drafts(cfg, tools, schedule, flows, app.state.background.briefs)
    app.state.panels = panels = _panels(store, service, runner)
    # Scheduled tasks run as agent turns: the runner hands each due one to the task runner.
    tasks = TaskRunner(schedule, service, runner.bus, finished, notify=reports)
    runner.connect(
        tasks.start,
        lambda: tasks.running > 0 or helpers.busy or flows.busy or service.working() > 0,
    )
    watcher.connect(service, runner.poke)
    service.add_finished(ConnectNotes(cfg.config_dir))  # a tool needed a sign-in: a Home card
    resume = SignInResume(service, runner.bus)  # a sign-in picks up the request that waited
    runner.add(mailbox := _mailbox(store, watcher, service, acct, reports))  # label "Enzo"
    await app.state.projects.all()  # no program of Enzo's own comes from one (enzo.programs)
    connectors = await _connectors(app, cfg, tools, acct, http, google, resume.signed_in)
    gone = await Boxes(private=(cfg.config_dir,)).recover()  # commands an Enzo that died left
    if not gone.sure:
        log.warning("boxes.unsure", extra={"left": list(gone.unsure)})
    # Turns that were going when Enzo closed are settled before anything runs (ADR 0116).
    unsure = await service.recover(await helpers.chats())
    runner.unsure = unsure
    runner.start()  # reminders due while Enzo was not running arrive now, marked late
    awake = Awake(lambda: bool(service.working()))  # a Mac does not sleep in the middle of a job
    awake.start()
    index.start()  # fetch the model if needed, then index what is new (the first time: all)
    await helpers.recover(unsure)  # helpers that were working pick up where they stopped
    await flows.recover()  # then workflow runs go on from their last finished step
    service.go_on()  # and the user's messages that waited, or were being answered (ADR 0117)
    try:
        yield
    finally:
        service.closing()  # what it still runs goes on at the next start (ADR 0117)
        await _close(
            flows.close,
            helpers.close,
            index.close,
            runner.stop,
            tasks.stop,
            panels.stop,
            mailbox.stop,
            service.close,
            app.state.background.close,  # watches and briefs
            functools.partial(_close_apps, browsers, desktops),
            connectors.close,
            awake.stop,
            http.aclose,
            web.aclose,
            store.close,
        )


#: How long closing may take altogether: the launcher kills a gateway after 20 s.
CLOSE_S = 10.0


async def _close(*parts: Callable[[], Awaitable[object]]) -> None:
    """Close the gateway's parts in order. A database that hangs must not keep Enzo from ending:
    once ``CLOSE_S`` is over the rest get a moment each, and the log names what was cut. The
    next start settles what that left (ADR 0116)."""
    now = asyncio.get_running_loop().time
    deadline = now() + CLOSE_S
    for part in parts:
        try:
            async with asyncio.timeout_at(max(deadline, now() + 0.2)):
                await part()
        except TimeoutError:
            log.error("gateway.close_cut", extra={"part": getattr(part, "__qualname__", "apps")})
        except Exception:  # one part that breaks must not leave the rest open
            log.exception("gateway.close_failed")


async def _connectors(
    app: FastAPI,
    cfg: Settings,
    tools: ToolRegistry,
    acct: AccountsService,
    http: httpx2.AsyncClient,
    google: GoogleConnectors,
    on_signed_in: Callable[[str], Awaitable[None]],
) -> "Connectors":
    """GitHub, Google and Google Maps (ADR 0012, 0026, 0080), then the user's own MCP servers
    (ADR 0062), listed in the background so a slow one never holds up the start."""
    servers = CustomServers(cfg.config_dir / "mcp-servers.json", acct.vault, reserved=RESERVED)
    app.state.custom_connectors = custom = UserConnectors(servers, tools, port=cfg.port)
    connectors = Connectors(tools, acct, http, google, custom=custom, on_signed_in=on_signed_in)
    await connectors.refresh("github")
    await connectors.refresh("google")
    await connectors.refresh("maps")
    acct.on_change(connectors.changed)
    custom.start()
    return connectors


def _surfaces(
    app: FastAPI, service: ConversationService, store: Store, cfg: Settings, images: ImageStore
) -> None:
    """The Library, documents, other chats and cards (spec §7.2.2, §10.2, §10.3; ADR 0042),
    Word and PDF documents (ADR 0044): one "documents" toolbox; and Ideas (ADR 0059)."""
    # Its documents are searched by meaning too (ADR 0047).
    library = Library(store.engine, cfg.workspace_dir, index=service.index)
    service.library = library
    if service.index is not None:
        app.state.notes = service.index.notes = Notes(
            store.engine, private=(cfg.workspace_dir, cfg.config_dir, data_dir(), state_dir())
        )
        for t in in_toolbox("documents", notes_tools(service.index)):
            service.registry.register(t)
    if service.delivery is not None:  # what a reply delivers joins the Library
        service.add_hook(KeepDelivered(library, service.delivery, store))
    # The user's own playbooks over the built-in ones, and learning new ones (ADR 0050).
    service.playbooks = playbooks = Playbooks(cfg.config_dir / "skills")
    service.about = About(cfg.config_dir / "about.md")
    service.persona = Persona(cfg.config_dir)  # Enzo's character and name (ADR 0081)
    playbooks.refresh(service.registry)
    # Things to do some day: the user's own, and Enzo's suggestions with why (ADR 0059).
    service.ideas = ideas = Ideas(store.engine)
    service.add_message_notes(Coach(store, playbooks, service.registry, ideas).note)
    for t in [
        *in_toolbox("playbooks", playbook_tools(playbooks, service.registry)),
        *in_toolbox("ideas", idea_tools(ideas)),
        *in_toolbox(
            "documents",
            # The demo's computer is not the visitor's: its documents stay out of reach (ADR 0103).
            document_tools(
                cfg.workspace_dir, library, private=(cfg.config_dir,), outside_ok=not cfg.demo
            ),
        ),
        *in_toolbox("documents", office_tools(cfg.workspace_dir, images)),
        *in_toolbox("chats", chat_tools(store)),
        *in_toolbox("cards", card_tools()),
    ]:
        service.registry.register(t)


def _media_tools(
    app: FastAPI,
    store: Store,
    config: BrainsConfig,
    acct: AccountsService,
    cfg: Settings,
    images: ImageStore,
) -> list[Tool[Any, Any]]:
    """Images and videos with the user's own accounts, with limits and provenance (ADR 0045);
    voice notes with the same accounts (ADR 0052)."""
    app.state.media = media = build_media(store, config, acct, cfg.workspace_dir, images)
    app.state.voice = build_voice(store, config, acct)
    return in_toolbox("media", media_tools(media))


async def _close_apps(browsers: Browsers, desktops: Desktops | None) -> None:
    """The browser and desktop apps Enzo was using are let go."""
    await browsers.close_all()
    if desktops:
        await desktops.close_all()


def _records(
    store: Store, cfg: Settings, index: SemanticIndex, keep_out: KeepOut
) -> tuple[Memory, Schedule, Goals, People, Tracked, Discretion]:
    """What Enzo keeps about the user's life, each store made once and shared by every part."""
    memory = Memory(store.engine, cfg.workspace_dir, index=index, keep_out=keep_out)
    schedule = Schedule(store.engine)
    goals = Goals(store.engine, cfg.workspace_dir, schedule)
    # The people in the user's life and what is tracked with them (ADR 0036).
    people = People(store.engine, cfg.workspace_dir, index=index, keep_out=keep_out)
    tracked = Tracked(store.engine, index=index)
    # What is sent out is checked for private details; the user's discretion rules (ADR 0029).
    discretion = Discretion(Rules(store.engine), memory, people)
    return memory, schedule, goals, people, tracked, discretion


def _accounts_and_brains(
    cfg: Settings,
    config: BrainsConfig,
    accounts: AccountsService | None,
    http: httpx2.AsyncClient,
    images: ImageStore,
) -> tuple[AccountsService, GoogleConnectors, Router]:
    """The user's own accounts (sign-ins and keys) and the router over the brains they open."""
    acct = accounts or build_accounts(cfg, config)
    if acct.chatgpt is None:
        acct.enable_chatgpt(host_id(cfg.config_dir), http)
    if acct.google is None:
        acct.enable_google(http, configured=_google_client(cfg), shipped=shipped.shipped_google())
    if acct.github is None:
        enable_github(acct, cfg, http)
    if acct.tavily is None:
        acct.enable_tavily(f"http://{LOOPBACK}:{cfg.port}")
    google = GoogleConnectors(lambda: acct.google)
    acct.set_google_check(google.check)
    env = os.environ if cfg.use_env_keys else None  # opt-in only (#24)
    router = Router(
        config,
        build=lambda c: build_brain(c, env, keys=acct.auth),
        available=lambda c: acct.usable(c) or has_key(c, env),
        images=images,
    )
    acct.on_change(router.forget)
    return acct, google, router


def _context_stores(
    store: Store, config: BrainsConfig, cfg: Settings
) -> tuple[OutputStore, SemanticIndex]:
    """Long texts kept as files (ADR 0024) and the index that finds things by meaning (ADR 0030)."""
    # Long tool results and pastes are kept whole in Enzo's private data folder.
    ctx = config.context
    outputs = OutputStore(
        data_dir() / "context",
        tool_inline_chars=ctx.tool_inline_chars,
        paste_inline_chars=ctx.paste_inline_chars,
        excerpt_chars=ctx.excerpt_chars,
    )
    # Search by meaning: a model on this computer, fetched once in the background.
    embedder = LocalEmbedder(data_dir() / "models") if cfg.embeddings == "local" else Off()
    return outputs, SemanticIndex(store.engine, embedder, stored=outputs.root)


def _workflows(
    store: Store,
    helpers: Subagents,
    schedule: Schedule,
    tools: ToolRegistry,
    bus: Bus,
    notify: Notify,
) -> Workflows:
    """Workflow runs over the helpers, and the brain's tools to start and stop them (ADR 0032).
    Needs the Library (``_surfaces``) for research reports."""
    flows = Workflows(helpers, WorkflowStore(store.engine), bus, BUILT_IN, notify=notify)
    # A deep-research report cites only pages its steps read, checked in code (ADR 0066).
    flows.finishers[DEEP_RESEARCH.name] = Research(
        store, helpers.store, helpers.service.library, helpers.service.outputs
    )
    for t in in_toolbox("workflows", workflow_tools(flows, schedule)):
        tools.register(t)
    return flows


def _panels(store: Store, service: ConversationService, runner: Runner) -> PanelRunner:
    """Panels on Home (ADR 0101): their runs on the runner's clock, and the brain's tools."""
    panels = PanelRunner(
        Panels(store.engine), runner.schedule, service, runner.bus, on_set=runner.poke
    )
    for t in in_toolbox("panels", panel_tools(panels)):
        service.registry.register(t)
    runner.add(panels)
    return panels


def _drafts(
    cfg: Settings, tools: ToolRegistry, schedule: Schedule, flows: Workflows, briefs: Briefs
) -> DraftReplies:
    """Draft replies ahead (ADR 0082): off until the user turns it on; then a drafting run after
    each brief, whose result lists the drafts really saved."""
    drafts = DraftReplies(cfg.config_dir, tools.get)
    for t in in_toolbox("schedule", draft_tools(drafts, schedule)):
        tools.register(t)
    flows.finishers[DRAFT_REPLIES.name] = finisher(drafts)
    briefs.then(after_brief(drafts, flows))
    return drafts


def _quiet(app: FastAPI, cfg: Settings, store: Store, runner: Runner, notify: Notify) -> Notify:
    """Quiet hours (ADR 0071): its gate for reports, and the note when the window ends."""
    app.state.quiet = quiet = QuietHours(
        cfg.config_dir, notify, lambda: typed_zone(store), clock=runner.clock, on_change=runner.poke
    )
    runner.add(quiet)
    return quiet.gate()


def _helpers(cfg: Settings, service: ConversationService, bus: Bus, notify: Notify) -> Subagents:
    """Long work handed to helpers, each in its own chat, and the brain's tools for it."""
    helpers = Subagents(
        service,
        HelperStore(service.store.engine),
        bus,
        max_working=cfg.helpers_max,
        steps=cfg.helper_steps,
        tokens=cfg.helper_tokens or None,
        notify=notify,
    )
    for t in in_toolbox("helpers", subagent_tools(helpers)):
        service.registry.register(t)
    return helpers


def _browsers(cfg: Settings, notify: Notify) -> Browsers:
    """Enzo's own browser profile, in its private data folder (ADR 0027)."""
    browsers = Browsers(
        data_dir() / "browser",
        executable=cfg.browser_path,
        headless=cfg.browser_headless,
        own_port=cfg.port,
        notify_user=notify,
    )
    browsers.recover()  # a browser left behind by a gateway that crashed
    return browsers


def _projects(app: FastAPI, store: Store, cfg: Settings) -> Projects:
    """Granted project folders; Enzo's own folders are never one."""
    app.state.projects = projects = Projects(
        store.engine,
        own=(cfg.workspace_dir, cfg.config_dir, data_dir(), state_dir()),
        workspace=cfg.workspace_dir,
    )
    return projects


def _desktops(cfg: Settings, config: BrainsConfig, notify: Notify, here: Notify) -> Desktops | None:
    """The computer's desktop (ADR 0035), where there is one: a Mac, or a Linux desktop.
    Screenshots are sized once for every brain that can see, so positions mean the same."""
    on = cfg.desktop if cfg.desktop is not None else has_display()
    if not on:
        return None
    return Desktops(
        desktop_backend,
        visions=list(config.vision.values()),
        notify_user=notify,
        notify_waiting=here,
        signs=Overlay,
    )


def _watcher(
    store: Store,
    http: httpx2.AsyncClient,
    tools: ToolRegistry,
    runner: Runner,
    cfg: Settings,
    notify: Notify,
) -> Watcher:
    """Watches check on the runner's clock with no model call; a change wakes a turn (ADR 0031).
    Their checks read through the connected accounts' tools, found by name when they run."""
    sources = Sources(
        http=http,
        tools=tools.get,
        own_port=cfg.port,
        local_ok=not cfg.demo,  # the demo's computer is not the visitor's (ADR 0103)
        on_missing=functools.partial(connect.missing_read, cfg.config_dir),  # a Home card (0102)
        trying=lambda group: group in tools.trying,
    )
    watcher = Watcher(Hooks(store.engine), sources, runner.bus, notify=notify)
    for t in in_toolbox("watches", watch_tools(watcher, on_set=runner.poke)):
        tools.register(t)
    runner.add(watcher)
    return watcher


def _mailbox(
    store: Store,
    watcher: Watcher,
    service: ConversationService,
    acct: AccountsService,
    notify: Notify,
) -> Mailbox:
    """Email Enzo (ADR 0090): picks up Gmail threads the user labels "Enzo", on the runner."""

    def me() -> str | None:
        credential = acct.google.credential() if acct.google else None
        return credential.email if credential else None

    mailbox = Mailbox(watcher.sources, store.engine, me=me, notify=notify)
    mailbox.connect(service)
    return mailbox


async def _refresh(deadlines: Deadlines) -> None:
    await deadlines.refresh()


def _background(  # noqa: PLR0913 - what watches and briefs read, and the runner's clock
    store: Store,
    http: httpx2.AsyncClient,
    tools: ToolRegistry,
    runner: Runner,
    cfg: Settings,
    notify: Notify,
    *,
    goals: Goals,
    people: People,
    tracked: Tracked,
    stored: Path,
    images: ImageStore,
) -> tuple[Background, Watcher]:
    """Watches, then the daily brief (ADR 0053): put together in code on the runner's clock,
    reading the calendar and email the way a watch does."""
    watcher = _watcher(store, http, tools, runner, cfg, notify)
    schedule = runner.schedule
    brief = Brief(
        schedule=schedule, goals=goals, people=people, tracked=tracked, reader=watcher.sources
    )
    briefs = Briefs(schedule, brief, runner.bus, notify=notify)
    for t in in_toolbox("schedule", brief_tools(schedule, brief, on_set=runner.poke)):
        tools.register(t)
    runner.add(briefs)
    # Deleted days after their last message, with the images only they held (ADR 0065).
    runner.add(TemporaryChats(store, stored, images=images))
    backups = None
    if auto_backup.enabled() and not cfg.demo:
        runner.add(backups := auto_backup.AutoBackup(store.engine, notify))
    return Background(schedule, runner.bus, runner, watcher, briefs, backups), watcher


def enable_github(acct: AccountsService, cfg: Settings, http: httpx2.AsyncClient) -> None:
    """Sign in with GitHub, through the user's own OAuth App when they set one, else Enzo's App."""
    if cfg.github_client_id and cfg.github_client_id.strip():
        acct.enable_github(cfg.github_client_id, http)
    elif (app := shipped.shipped_github(cfg.github_client_secret)) is not None:
        acct.enable_github(app.client_id, http, app=app, port=cfg.port)


def _google_client(cfg: Settings) -> GoogleClient | None:
    """A Google OAuth client from configuration (ADR 0026), when one is set."""
    if not cfg.google_client_id:
        return None
    return GoogleClient(client_id=cfg.google_client_id, client_secret=cfg.google_client_secret)


def _finish(app: FastAPI, cfg: Settings) -> None:
    """Log redaction, the origin and host checks, and the built-in web app."""
    access = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, RedactAuthQuery) for f in access.filters):
        access.addFilter(RedactAuthQuery())
    # A page on another site can make the browser send requests here: its changes are refused.
    app.add_middleware(SameSiteOnly, hosts=cfg.allowed_hosts)
    if cfg.env != "test":
        # Only local names reach the gateway: a web page that rebinds its own domain to 127.0.0.1
        # (DNS rebinding) is refused instead of driving Enzo.
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(cfg.allowed_hosts))
    web = resources.files("enzo") / "webapp"
    if (web / "index.html").is_file():
        # An installed Enzo serves its web app itself (#23): routes above win, the rest is the app.
        app.mount("/", StaticFiles(directory=str(web), html=True), name="web")
    # Outermost: every response, a refusal included, keeps the browser to Enzo's origin.
    app.add_middleware(SecurityHeaders)


def _failures(app: FastAPI) -> None:
    """What a request that fails answers, when not simply "internal error"."""
    app.exception_handler(RequestValidationError)(_invalid_request)
    for broken in (DBAPIError, OSError):  # a lost database connection, or none to be had
        app.exception_handler(broken)(_database_down)


async def _invalid_request(_request: Request, exc: RequestValidationError) -> JSONResponse:
    """Say which field is wrong and why, never echo what was sent: it may be a secret (§11.2)."""
    errors = [{k: v for k, v in e.items() if k != "input"} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": jsonable_encoder(errors)})


async def _database_down(request: Request, exc: Exception) -> JSONResponse:
    """While Enzo's own database is down the apps say so, not "internal error" (ADR 0016)."""
    if disk.is_full(exc):
        return JSONResponse(status_code=507, content={"detail": disk.FULL})
    watch: Watch | None = getattr(request.app.state, "database", None)
    problem = watch.problem if watch is not None else None
    if problem is None:
        raise exc
    return JSONResponse(status_code=503, content={"detail": problem})


_LABELS = {"github": "GitHub", "maps": "Google Maps", "google": "Google"}


class Connectors:
    """Keeps each connector's tools in step with its account: they appear when it connects and
    go away when it disconnects. A connector that cannot be reached is logged, never fatal."""

    def __init__(
        self,
        registry: ToolRegistry,
        accounts: AccountsService,
        http: httpx2.AsyncClient,
        google: GoogleConnectors | None = None,
        *,
        custom: UserConnectors | None = None,
        on_signed_in: Callable[[str], Awaitable[None]] | None = None,
    ) -> None:
        self._registry = registry
        self._accounts = accounts
        self._http = http
        self._google = google
        self._custom = custom
        #: Told, once its tools are in, that an account was just connected (ADR 0088).
        self._on_signed_in = on_signed_in
        self._tasks: set[asyncio.Task[None]] = set()
        #: Per connector, the latest refresh: an older one still listing changes nothing.
        self._latest: dict[str, int] = {}
        #: Out of reach when its tools were listed: tried again by itself.
        self._again = TryAgain(self.refresh)

    async def refresh(self, name: str) -> None:
        run = self._latest[name] = self._latest.get(name, 0) + 1
        self._again.hold(name)
        failed: Exception | None = None
        if name == "google" and self._google is not None:
            loaded = await self._google.tools()  # never raises
            failed = self._google.unreached
        elif name in ("github", "maps"):
            loaded, failed = await self._listed(name)
        else:
            return
        if self._latest[name] == run:  # else a later change (a disconnect) decides
            problem = None if loaded or name == "google" else self._accounts.problem(name)
            own_gh = name == "github" and not loaded and failed is None and problem is None
            if own_gh:
                # No account connected: the user's own gh, never both (ADR 0132).
                loaded = gh_tools()
            self._registry.replace_group(name, loaded, always=own_gh)
            if failed is not None:
                why, passes = why_not(_LABELS[name], failed)
                if passes:
                    why = f"{why.rstrip('.')}. {KEEPS_TRYING}"
                    self._again.later(name, busy=busy(failed))
                    self._registry.trying.add(name)
                else:
                    self._again.stop(name)
                    self._registry.trying.discard(name)
                problem = problem or (why if not loaded else None)
            else:
                self._again.stop(name)
                self._registry.trying.discard(name)
            if problem is None:
                self._registry.unusable.pop(name, None)
            else:  # a saved account this Enzo cannot use: loading its toolbox says why (#233)
                self._registry.unusable[name] = problem

    async def _listed(self, name: str) -> tuple[list[Tool[Any, Any]], Exception | None]:
        try:
            loaded = (
                await github_tools(
                    self._accounts.github_token,
                    self._http,
                    install_url=app.install_url if (app := self._accounts.github_app()) else None,
                )
                if name == "github"
                else await maps_tools(functools.partial(self._accounts.api_key, name))
            )
        except Exception as exc:  # unreachable or rejected: keep running without these tools
            log.warning("connector unavailable", extra={"connector": name, "error": str(exc)})
            return [], exc
        return loaded, None

    async def _changed(self, name: str) -> None:
        await self.refresh(name)
        if self._on_signed_in is not None and self._accounts.connected(name):
            await self._on_signed_in(name)

    def changed(self, name: str) -> None:
        task = asyncio.get_running_loop().create_task(self._changed(name))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def close(self) -> None:
        if self._accounts.github is not None:
            await self._accounts.github.close()
        if self._accounts.tavily is not None:
            await self._accounts.tavily.close()
        await self._again.close()
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        if self._custom is not None:
            await self._custom.close()


class StripApiPrefix:
    """``/api/brains`` is ``/brains``: the web app reaches the gateway the same way in development
    (through Vite) and when the gateway serves it."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if scope["type"] in ("http", "websocket") and (path == "/api" or path.startswith("/api/")):
            scope = {**scope, "path": path[4:] or "/", "raw_path": None}
        await self.app(scope, receive, send)
