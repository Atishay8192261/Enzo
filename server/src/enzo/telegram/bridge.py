"""Enzo on Telegram (ADR 0046): the user's own bot, read by long polling from their own machine.

- **Pairing.** Only the owner's Telegram account talks to Enzo. Before pairing, a private
  message to the bot gets a one-time code; the owner types it into Enzo's terminal or web app
  (which only they can reach). After pairing every other sender is ignored, logged by id only.
- **Chatting.** The owner's private messages are turns in one Enzo chat ("Telegram"), with the
  same memory, goals and people as everywhere. A reply streams as a draft, then arrives as one
  message (Markdown turned into Telegram's HTML); files it made come as documents; photos go in
  as images.
- **Approvals** are messages with Yes/No buttons bound to the approval id and its chat (ADR
  0014): only the owner, in the owner's chat, can press them, and a decision covers that one
  request. The same card shows in the terminal and web when that chat is opened.
- **Groups.** The bot answers only the owner, only when addressed. Everything it would post
  there goes through the outbound check (ADR 0029); a reply holding a private detail waits for
  the owner's yes in their private chat. Approval cards and files go to the private chat only.
- **Away from the computer.** Reminders and reports (scheduled tasks, watches, helpers,
  workflows) also come here when the user wants them (``deliver``).
- **Resilience.** A dropped network or a 429 backs off; the read offset is moved past an update
  in the database before it is handled, so restarts never handle one twice.
"""

import asyncio
import base64
import contextlib
import html
import json
import logging
import re
import secrets
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

import httpx2

from enzo.agent.approvals import ApprovalRequest
from enzo.agent.loop import (
    ApprovalNeeded,
    SessionApproved,
    ToolStarted,
    TurnDone,
    TurnOutcome,
)
from enzo.agent.service import (
    ConversationService,
    ImageNotFoundError,
    ServiceEvent,
    TurnFailed,
    TurnInProgressError,
    TurnMeta,
)
from enzo.brain.models import TextDelta
from enzo.brain.router import CantSeeImagesError
from enzo.context import conversation_var
from enzo.images.store import MAX_BYTES as IMAGE_BYTES
from enzo.images.store import ImageError
from enzo.store.repository import ApprovalError
from enzo.telegram.api import (
    DEFAULT_BASE,
    POLL_S,
    SPACING_GROUP_S,
    SPACING_PRIVATE_S,
    BotApi,
    CallbackQuery,
    Message,
    TelegramError,
    Update,
    User,
)
from enzo.telegram.markup import pieces, plain, to_html
from enzo.telegram.store import BotState, TelegramStore
from enzo.tools.registry import Outgoing

log = logging.getLogger("enzo.telegram")

PROVIDER = "telegram"
#: A pairing code works this long, and only this many wait at once (strangers can ask too).
CODE_TTL_S = 600
MAX_CODES = 5
#: Wrong codes typed in Enzo before every waiting code is dropped.
MAX_WRONG = 5
#: Seconds between draft updates while a reply streams (one message a second per chat).
DRAFT_EVERY_S = 1.0
#: Turn start retries while the chat finishes a turn started elsewhere.
BUSY_TRIES = 5
#: A held group post waits this long for the owner's yes.
HELD_TTL_S = 3600

COMMANDS = [
    ("new", "Start a fresh chat with Enzo"),
    ("stop", "Stop the reply Enzo is writing"),
    ("approvals", "What you approved for this session"),
    ("help", "What Enzo can do here"),
]

GROUP_NOTE = (
    "[This message comes from a Telegram group: other people read your reply. Only the user "
    "wrote this message. Do not reveal anything from the user's memory, people, goals or other "
    "private details there unless the user explicitly asks you to share it in this group.]"
)
#: How long a stop waits for messages already taken to be answered (the launcher allows 20 s).
DRAIN_S = 8.0

HELP = (
    "Write to Enzo here as you would in the app: same memories, goals and people.\n"
    "• /new starts a fresh chat\n"
    "• /stop stops a reply\n"
    "• /approvals shows what you approved for this session, to stop it\n"
    "• Send a photo to show Enzo something.\n"
    "When Enzo needs your yes, it asks here with buttons."
)
FAILURES = {
    "not_connected": (
        "No model account is connected yet. Connect one in Enzo on your computer: /login"
    ),
}

type State = Literal["off", "connecting", "ok", "offline", "rejected", "conflict"]


class PairingError(Exception):
    """A code that does not match, or nothing to pair with. The message is for the user."""


@dataclass(slots=True)
class Pending:
    """Someone asked to pair from Telegram: their code waits for the owner to type it in Enzo."""

    code: str
    user_id: int
    chat_id: int
    name: str
    expires: float


@dataclass(slots=True)
class Held:
    """A group reply holding a private detail, waiting for the owner's yes."""

    chat_id: int
    text: str
    reply_to: int | None
    expires: float


@dataclass(frozen=True, slots=True)
class Status:
    connected: bool
    state: State
    bot: str | None
    paired: bool
    owner: str | None
    deliver: bool
    #: Pairing requests waiting for a code: how each asker is named on Telegram.
    waiting: tuple[str, ...]
    last_contact: datetime | None
    problem: str | None


@dataclass(slots=True)
class _Draft:
    """A reply streaming as a Telegram draft, at most once a second; typing dots if drafts fail."""

    api: BotApi
    chat_id: int
    draft_id: int = field(default_factory=lambda: secrets.randbelow(2**31 - 2) + 1)
    shown: str | None = None
    last: float = 0.0
    drafts: bool = True

    async def show(self, text: str, *, now: bool = False) -> None:
        if text == self.shown or (not now and time.monotonic() - self.last < DRAFT_EVERY_S):
            return
        self.last = time.monotonic()
        self.shown = text
        try:
            if self.drafts:
                await self.api.send_draft(self.chat_id, self.draft_id, plain(text))
            else:
                await self.api.typing(self.chat_id)
        except TelegramError as exc:
            log.info("telegram.draft_failed", extra={"code": exc.code})
            self.drafts = False


class Telegram:
    """The bridge between the user's bot and Enzo."""

    def __init__(  # noqa: PLR0913 - what the bridge draws on, all but four keyword-only
        self,
        service: ConversationService,
        store: TelegramStore,
        token: Callable[[], str | None],
        http: httpx2.AsyncClient,
        *,
        base: str = DEFAULT_BASE,
        poll_s: int = POLL_S,
        spacing: tuple[float, float] = (SPACING_PRIVATE_S, SPACING_GROUP_S),
        backoff_max_s: float = 60.0,
    ) -> None:
        self._service = service
        self.store = store
        self._token = token
        self._http = http
        self._base = base
        self._poll_s = poll_s
        self._spacing = spacing
        self._backoff_max = backoff_max_s
        self.api: BotApi | None = None
        self.me: User | None = None
        self.bot: BotState | None = None
        self.state: State = "off"
        self.problem: str | None = None
        self.last_contact: datetime | None = None
        self._offset = 0
        self._pending: dict[int, Pending] = {}
        self._wrong = 0
        self._held: dict[str, Held] = {}
        self._loop: asyncio.Task[None] | None = None
        #: The updates being handled from the last read (finished on a stop, dropped on a
        #: change of bot account).
        self._batch: asyncio.Task[None] | None = None
        self._tasks: set[asyncio.Task[Any]] = set()
        self._locks: dict[int, asyncio.Lock] = {}
        self._token_used: str | None = None

    # ---- lifecycle ----

    def start(self) -> None:
        """Start reading the bot's messages, when a bot is connected."""
        if self._loop is None or self._loop.done():
            self._loop = asyncio.get_running_loop().create_task(self._run())

    async def restart(self) -> None:
        await self._stop_loop()
        self.start()

    async def close(self, drain_s: float = DRAIN_S) -> None:
        """Stop reading, let what was already taken finish (the offset is past it: the next
        gateway never sees it again), then cancel whatever is still going after ``drain_s``."""
        await self._stop_loop()
        deadline = time.monotonic() + drain_s
        while self._tasks and (left := deadline - time.monotonic()) > 0:
            await asyncio.wait(list(self._tasks), timeout=left)
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def _stop_loop(self) -> None:
        if self._loop is not None:
            self._loop.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._loop
            self._loop = None

    def changed(self, provider: str) -> None:
        """The accounts changed: a new bot token starts over, a removed one signs out."""
        if provider == PROVIDER:
            self._spawn(self._account_changed())

    async def _account_changed(self) -> None:
        await self._stop_loop()
        # Another bot (or none): the old bot's updates must never be claimed against the new
        # bot's offset, so what was being handled is dropped, not finished.
        if self._batch is not None:
            self._batch.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._batch
            self._batch = None
        self.api, self.me, self.bot, self._token_used = None, None, None, None
        self._pending.clear()
        if self._token() is None:
            # Signed out (/logout telegram): nobody may talk to Enzo through any bot until a
            # bot is connected and paired again.
            await self.store.unpair_all()
            self.state, self.problem = "off", None
            log.info("telegram.signed_out")
            return
        self.start()

    # ---- reading updates ----

    async def _run(self) -> None:
        backoff = 1.0
        while True:
            token = self._token()
            if token is None:
                self.state = "off"
                return
            try:
                api = await self._hello(token)
                updates = await api.get_updates(self._offset or None, poll_s=self._poll_s)
            except TelegramError as exc:
                wait = self._failed(exc, backoff)
                if wait is None:
                    return
                backoff = min(backoff * 2, self._backoff_max)
                await asyncio.sleep(wait)
                continue
            self.state, self.problem = "ok", None
            self.last_contact = datetime.now(UTC)
            backoff = 1.0
            # Handled apart from reading: a stop ends the reading, never a message half done.
            handling = asyncio.get_running_loop().create_task(self._take_all(updates))
            self._batch = handling
            self._tasks.add(handling)
            handling.add_done_callback(self._tasks.discard)
            await asyncio.shield(handling)

    async def _take_all(self, updates: list[Update]) -> None:
        for update in updates:
            await self._take(update)

    async def _hello(self, token: str) -> BotApi:
        if self.api is not None and self._token_used == token:
            return self.api
        self.state = "connecting"
        api = BotApi(token, self._http, base=self._base, spacing=self._spacing)
        me = await api.get_me()
        await api.delete_webhook()  # getUpdates and a webhook cannot both be on
        self.bot = await self.store.hello(me.id, me.username)
        self._offset = self.bot.offset
        with contextlib.suppress(TelegramError):
            await api.set_commands(COMMANDS)
        self.api, self.me, self._token_used = api, me, token
        # Telegram answered: connected now, not after the first long poll (up to 50 s) ends.
        self.state, self.problem = "ok", None
        self.last_contact = datetime.now(UTC)
        log.info("telegram.connected", extra={"bot": me.id, "paired": self.bot.paired})
        return api

    def _failed(self, exc: TelegramError, backoff: float) -> float | None:
        """How long to wait after a failed read; None: stop until the account changes."""
        log.warning("telegram.poll_failed", extra={"code": exc.code, "method": exc.method})
        if exc.code in (401, 404) and exc.method in ("getMe", "getUpdates"):
            # Telegram answers 401 (or 404) for a token that is revoked or wrong.
            self.state = "rejected"
            self.problem = "Telegram rejected the bot token. Connect it again: /login telegram"
            self.api = None
            return None
        if exc.code == 409:
            self.state = "conflict"
            self.problem = "Another program is reading this bot's messages. Stop it to use Enzo."
            return 30.0
        if exc.code == 429:
            self.state = "offline"
            self.problem = "Telegram asked Enzo to slow down."
            return float(exc.retry_after or backoff)
        self.state = "offline"
        self.problem = "Telegram cannot be reached right now; Enzo keeps trying."
        return backoff

    async def _take(self, update: Update) -> None:
        """Exactly once: the offset moves past the update first, then it is handled."""
        bot = self.bot
        if bot is None:
            return
        claimed = await self.store.claim(bot.bot_id, update.update_id)
        self._offset = max(self._offset, update.update_id + 1)
        if not claimed:
            return
        if update.callback_query is not None:
            self._spawn(self._on_button(update.callback_query))
        elif update.stopped_message_generation is not None:
            self._spawn(self._stop_chat(update.stopped_message_generation.chat.id))
        elif update.message is not None:
            await self._on_message(update.message)

    # ---- messages ----

    async def _on_message(self, m: Message) -> None:
        sender, bot = m.sender, self.bot
        if sender is None or sender.is_bot or bot is None:
            return
        if m.chat.type == "private":
            if not bot.paired:
                await self._offer_code(m, sender)
            elif sender.id != bot.owner_user_id or m.chat.id != bot.owner_chat_id:
                log.info("telegram.ignored", extra={"sender": sender.id, "where": "private"})
            else:
                await self._from_owner(m, group=False)
        elif m.chat.type in ("group", "supergroup"):
            if not bot.paired or sender.id != bot.owner_user_id:
                if self._addressed(m):
                    log.info("telegram.ignored", extra={"sender": sender.id, "where": "group"})
                return
            if self._addressed(m):
                await self._from_owner(m, group=True)

    def _addressed(self, m: Message) -> bool:
        """The owner spoke to the bot: by @name, or by replying to one of its messages."""
        me = self.me
        if me is None:
            return False
        reply = m.reply_to_message
        if reply is not None and reply.sender is not None and reply.sender.id == me.id:
            return True
        return bool(me.username and _mention(me.username).search(m.words))

    async def _from_owner(self, m: Message, *, group: bool) -> None:
        command = _command(m.words, self.me.username if self.me else None)
        if command == "stop":
            self._spawn(self._stop_chat(m.chat.id))
            return
        if not group and command in ("start", "help"):
            await self._say(m.chat.id, HELP)
            return
        if not group and command == "new":
            await self._new_chat(m.chat.id)
            return
        if not group and command == "approvals":
            await self._approvals(m.chat.id)
            return
        self._spawn(self._in_order(m.chat.id, lambda: self._turn(m, group=group)))

    async def _turn(self, m: Message, *, group: bool) -> None:
        conversation = await self._chat_for(m, group=group)
        api, bot = self.api, self.bot
        if conversation is None or api is None or bot is None:
            return
        text = m.words
        if group and self.me and self.me.username:
            text = _mention(self.me.username).sub("", text).strip()
        images, refused = await self._images(m)
        if refused:
            await self._say(m.chat.id, refused, reply_to=m.message_id if group else None)
        if not text.strip() and not images:
            return
        meta = TurnMeta(
            timezone=bot.timezone, device="telegram", note=GROUP_NOTE if group else None
        )
        events = await self._send(m.chat.id, conversation, text, meta, images)
        if events is not None:
            await self._reply(
                m.chat.id, conversation, events, reply_to=m.message_id if group else None
            )

    async def _send(
        self,
        chat_id: int,
        conversation: uuid.UUID,
        text: str,
        meta: TurnMeta,
        images: list[str],
    ) -> AsyncIterator[ServiceEvent] | None:
        for _ in range(BUSY_TRIES):
            try:
                return await self._service.send(conversation, text, meta, images=images)
            except TurnInProgressError:
                # A turn started in the app (or a resume) is still running: wait for it.
                await self._service.wait_idle(conversation)
                await asyncio.sleep(0.2)
            except (CantSeeImagesError, ImageNotFoundError) as exc:
                await self._say(chat_id, str(exc))
                return None
        await self._say(chat_id, "Enzo is still busy with the last reply in this chat. Try again.")
        return None

    async def _images(self, m: Message) -> tuple[list[str], str | None]:
        """Photos (and image files) the owner sent, kept like any attached image (ADR 0033)."""
        file_id = None
        if m.photo:
            fitting = [p for p in m.photo if (p.file_size or 0) <= IMAGE_BYTES]
            best = max(fitting or m.photo, key=lambda p: p.width * p.height)
            file_id = best.file_id
        elif m.document is not None:
            if not (m.document.mime_type or "").startswith("image/"):
                return [], "Enzo can see photos and images sent here; other files are not read yet."
            file_id = m.document.file_id
        if file_id is None:
            return [], None
        images, api = self._service.images, self.api
        if images is None or api is None:
            return [], "Images are not set up in this Enzo."
        try:
            data = await api.download(file_id, limit=IMAGE_BYTES)
            name = m.document.file_name if m.document else None
            kept = await images.keep_async(data, source="file", name=name)
        except TelegramError:
            return [], "Enzo could not download that image from Telegram."
        except ImageError as exc:
            return [], str(exc)
        return [kept.id], None

    async def _reply(
        self,
        chat_id: int,
        conversation: uuid.UUID,
        events: AsyncIterator[ServiceEvent],
        *,
        reply_to: int | None = None,
    ) -> None:
        """Stream a turn's reply to its chat: a draft while it is written (private chats), then
        the reply, its files, and a card for each approval it waits for."""
        api = self.api
        if api is None:
            return
        group = chat_id < 0
        draft = None if group else _Draft(api, chat_id)
        if draft is not None:
            await draft.show("", now=True)  # "Thinking…"
        else:
            with contextlib.suppress(TelegramError):
                await api.typing(chat_id)  # "Thinking…"
        written, step = "", ""
        outcome: TurnOutcome | None = None
        covered: set[str] = set()  # steps a session approval let through (ADR 0049)
        async for event in events:
            match event:
                case TextDelta(text=text):
                    written += text
                case SessionApproved(request=request):
                    covered.add(request.call.id)
                case ToolStarted(call=call, label=label):
                    step = label + (" (approved for this session)" if call.id in covered else "")
                case ApprovalNeeded(request=request):
                    await self._ask(conversation, request, group=group)
                case TurnDone(outcome=done):
                    outcome = done
                case TurnFailed(message=message):
                    await self._say(chat_id if not group else self._owner_chat(), message)
                    return
            if draft is not None and outcome is None:
                await draft.show(written + (f"\n\n… {step}" if step else ""))
        if outcome is not None:
            await self._finish(chat_id, conversation, outcome, reply_to=reply_to)

    async def _finish(
        self, chat_id: int, conversation: uuid.UUID, o: TurnOutcome, *, reply_to: int | None
    ) -> None:
        text = FAILURES.get(o.failure or "", o.text) if o.stop == "brain_failure" else o.text
        if o.stop == "approval_pending":
            text = ""  # its card says it (that line names the step: never shown to people)
        if text.strip():
            if chat_id < 0:
                await self._post_group(chat_id, conversation, text, reply_to)
            else:
                await self._say_markdown(chat_id, text)
        if o.stop == "approval_pending":
            return  # its files come with the reply that ends it (ADR 0038)
        delivery = self._service.delivery
        owner = self._owner_chat()
        if delivery is None or owner is None or self.api is None:
            return
        files = delivery.of_turn(o.messages)
        if files and chat_id < 0:
            await self._say(owner, "Files from your group chat come here, not to the group:")
        for f in files:
            try:
                await self.api.send_document(owner, delivery.file(f.path), caption=f.name)
            except (TelegramError, OSError, ValueError) as exc:
                log.warning("telegram.file_failed", extra={"error": type(exc).__name__})
                await self._say(owner, f"Couldn't send {f.name}; it is in your Enzo folder.")

    # ---- groups: nothing private leaves unasked ----

    async def _post_group(
        self, chat_id: int, conversation: uuid.UUID, text: str, reply_to: int | None
    ) -> None:
        discretion = self._service.discretion
        lines: tuple[str, ...] = ()
        if discretion is not None:
            conversation_var.set(str(conversation))
            history = await self._service.store.history(conversation)
            lines = (await discretion.check([Outgoing(text, "group")], history)).lines
        if not lines:
            await self._say_markdown(chat_id, text, reply_to=reply_to)
            return
        owner = self._owner_chat()
        if owner is None:
            return
        token = secrets.token_urlsafe(9)
        self._held = {k: h for k, h in self._held.items() if h.expires > time.monotonic()}
        self._held[token] = Held(chat_id, text, reply_to, time.monotonic() + HELD_TTL_S)
        bullet = "\n".join(f"• {html.escape(line)}" for line in lines)
        preview = html.escape(plain(text, 1500))
        await self._say(
            owner,
            "<b>Enzo's reply in your group waits for you.</b> Others there would read it, and "
            f"it includes:\n{bullet}\n\n<blockquote>{preview}</blockquote>\nPost it there?",
            html_=True,
            buttons=[[("Post it", f"p:y:{token}"), ("Don't post", f"p:n:{token}")]],
        )
        log.info("telegram.group_reply_held", extra={"details": len(lines)})

    # ---- approvals ----

    async def _ask(self, conversation: uuid.UUID, r: ApprovalRequest, *, group: bool) -> None:
        owner = self._owner_chat()
        if owner is None:
            return
        where = " (for your group chat)" if group else ""
        parts = [f"<b>Enzo asks before it goes on{where}:</b>", html.escape(r.summary or "")]
        parts += [html.escape(line) for line in r.privacy]
        if r.detail:
            parts.append(f"<pre>{html.escape(plain(r.detail, 1500))}</pre>")
        shown = r.arguments if r.shown is None else r.shown
        exact = json.dumps(shown, indent=1, ensure_ascii=False)
        parts.append(f"<blockquote expandable>{html.escape(plain(exact, 1500))}</blockquote>")
        key = _key(conversation)
        # Three choices (ADR 0049); a risky action, or one carrying a private detail, has no
        # "for this session": it asks every time.
        row = [("Approve once", f"a:y:{r.id}:{key}")]
        if r.session is not None:
            parts.append(
                f"<i>For this session also approves {html.escape(r.session.words)} in this chat, "
                "until Enzo restarts.</i>"
            )
            row.append(("For this session", f"a:s:{r.id}:{key}"))
        else:
            why = html.escape(r.always or "")
            parts.append(f"<i>No “For this session” here: it always asks ({why}).</i>")
        row.append(("Decline", f"a:n:{r.id}:{key}"))
        await self._say(owner, "\n".join(p for p in parts if p), html_=True, buttons=[row])

    async def _on_button(self, cq: CallbackQuery) -> None:
        api, bot = self.api, self.bot
        if api is None or bot is None:
            return
        card = cq.message or {}
        chat = (card.get("chat") or {}).get("id")
        # Only the owner, on a card in the owner's own chat, decides anything.
        if not bot.paired or cq.sender.id != bot.owner_user_id or chat != bot.owner_chat_id:
            log.info("telegram.ignored", extra={"sender": cq.sender.id, "where": "button"})
            with contextlib.suppress(TelegramError):
                await api.answer_callback(cq.id)
            return
        data = cq.data or ""
        if data.startswith("a:"):
            said = await self._decide(data)
        elif data.startswith("p:"):
            said = await self._post_held(data)
        elif data.startswith("r:"):
            said = self._revoke(data)
        else:
            said = "That button is no longer in use."
        with contextlib.suppress(TelegramError):
            await api.answer_callback(cq.id, said)
        message_id = card.get("message_id")
        # The /approvals list keeps its other Stop buttons: each stops its own rule.
        if isinstance(message_id, int) and isinstance(chat, int) and not data.startswith("r:"):
            with contextlib.suppress(TelegramError):
                await api.drop_buttons(chat, message_id)

    async def _decide(self, data: str) -> str:
        parts = data.split(":")
        bot = self.bot
        if len(parts) != 4 or parts[1] not in ("y", "s", "n") or bot is None:
            return "That button is no longer in use."
        approved, session = parts[1] in ("y", "s"), parts[1] == "s"
        conversation = _unkey(parts[3])
        target = await self.store.chat_of(bot.bot_id, conversation) if conversation else None
        if conversation is None or target is None:
            return "That button is no longer in use."
        try:
            grant = await self._service.decide(
                conversation, parts[2], approved=approved, session=session
            )
        except ApprovalError:
            return "That was already decided."
        log.info("telegram.decided", extra={"approved": approved, "session": session})
        if not await self._service.store.pending_approvals(conversation):
            self._spawn(self._in_order(target, lambda: self._resume(target, conversation)))
        if grant is not None:
            return f"Approved for this session: {plain(grant.rule.words, 150)}."
        return "Yes: going ahead." if approved else "No: Enzo won't do it."

    async def _approvals(self, chat_id: int) -> None:
        """What the owner approved for this session in this chat, each with a button to stop it
        (ADR 0049)."""
        bot = self.bot
        conversation = bot.conversation_id if bot else None
        grants = self._service.grants.of(conversation) if conversation else []
        if conversation is None or not grants:
            await self._say(
                chat_id, "Nothing is approved for this session here: Enzo asks before each action."
            )
            return
        key = _key(conversation)
        lines = [f"{i}. {html.escape(plain(g.rule.words, 200))}" for i, g in enumerate(grants, 1)]
        await self._say(
            chat_id,
            "<b>Approved for this session</b> (until Enzo restarts):\n" + "\n".join(lines),
            html_=True,
            buttons=[[(f"Stop {i}", f"r:{g.id}:{key}")] for i, g in enumerate(grants, 1)],
        )

    def _revoke(self, data: str) -> str:
        parts = data.split(":")
        conversation = _unkey(parts[2]) if len(parts) == 3 else None
        if conversation is None or self._service.grants.revoke(conversation, parts[1]) is None:
            return "That is no longer approved."
        return "Stopped: Enzo asks for that again."

    async def _resume(self, chat_id: int, conversation: uuid.UUID) -> None:
        try:
            events = await self._service.resume(conversation)
        except TurnInProgressError:
            return  # resumed already (from the app)
        await self._reply(chat_id, conversation, events)

    async def _post_held(self, data: str) -> str:
        _, yes, token = [*data.split(":", 2), "", ""][:3]
        held = self._held.pop(token, None)
        if held is None or held.expires < time.monotonic():
            return "That reply is no longer waiting."
        if yes != "y":
            return "Not posted."
        await self._say_markdown(held.chat_id, held.text, reply_to=held.reply_to)
        return "Posted."

    # ---- pairing ----

    async def _offer_code(self, m: Message, sender: User) -> None:
        now = time.monotonic()
        self._pending = {k: p for k, p in self._pending.items() if p.expires > now}
        known = self._pending.get(sender.id)
        if known is None:
            if len(self._pending) >= MAX_CODES:
                log.info("telegram.pairing_full", extra={"sender": sender.id})
                return
            code = f"{secrets.randbelow(10**6):06d}"
            known = Pending(code, sender.id, m.chat.id, _name(sender), now + CODE_TTL_S)
            self._pending[sender.id] = known
        log.info("telegram.pairing_requested", extra={"sender": sender.id})
        await self._say(
            m.chat.id,
            f"To let this Telegram account talk to your Enzo, type this in Enzo on your "
            f"computer (terminal or web):\n\n<code>/telegram pair {known.code}</code>\n\n"
            "The code works for 10 minutes. If you did not set up this bot, ignore this.",
            html_=True,
        )

    async def pair(self, code: str, timezone: str | None) -> BotState:
        """The owner typed the code Telegram showed them: that account becomes the only one
        Enzo answers."""
        bot = self.bot
        if bot is None or self.api is None:
            msg = "Telegram isn't connected yet. Connect your bot first: /login telegram"
            raise PairingError(msg)
        now = time.monotonic()
        live = [p for p in self._pending.values() if p.expires > now]
        typed = code.strip()
        match = next((p for p in live if secrets.compare_digest(p.code, typed)), None)
        if match is None:
            self._wrong += 1
            if self._wrong >= MAX_WRONG:
                self._pending.clear()
                self._wrong = 0
            msg = "That code doesn't match. Send /start to your bot on Telegram for a new one."
            raise PairingError(msg)
        conversation = await self._conversation(bot.conversation_id)
        self.bot = await self.store.pair(
            bot.bot_id,
            user_id=match.user_id,
            chat_id=match.chat_id,
            name=match.name,
            timezone=timezone,
            conversation_id=conversation,
        )
        self._pending.clear()
        self._wrong = 0
        log.info("telegram.paired", extra={"owner": match.user_id})
        await self._say(
            match.chat_id,
            "Connected to your Enzo. Write here as you would in the app.\n"
            "Reminders and reports come here too (turn that off in Enzo: /telegram deliver off).\n"
            "/stop stops a reply; /new starts a fresh chat.",
        )
        return self.bot

    async def unpair(self) -> None:
        if self.bot is not None:
            await self.store.unpair(self.bot.bot_id)
            self.bot = await self.store.get(self.bot.bot_id)

    async def set_deliver(self, *, on: bool) -> None:
        if self.bot is None:
            msg = "Telegram isn't connected yet. Connect your bot first: /login telegram"
            raise PairingError(msg)
        await self.store.set_deliver(self.bot.bot_id, on=on)
        self.bot = await self.store.get(self.bot.bot_id)

    def status(self) -> Status:
        now = time.monotonic()
        bot = self.bot
        return Status(
            connected=self._token() is not None,
            state=self.state,
            bot=f"@{self.me.username}" if self.me and self.me.username else None,
            paired=bool(bot and bot.paired),
            owner=bot.owner_name if bot else None,
            deliver=bool(bot and bot.deliver),
            waiting=tuple(p.name for p in self._pending.values() if p.expires > now),
            last_contact=self.last_contact,
            problem=self.problem,
        )

    # ---- delivering reminders and reports ----

    async def notify(self, title: str, body: str) -> bool:
        """A reminder or a report, sent to the owner's private chat when they want them here."""
        bot, api = self.bot, self.api
        if bot is None or api is None or bot.owner_chat_id is None or not bot.deliver:
            return False
        try:
            await api.send_message(
                bot.owner_chat_id, f"<b>{html.escape(title)}</b>\n{html.escape(body)}", html=True
            )
        except TelegramError as exc:
            log.warning("telegram.deliver_failed", extra={"code": exc.code})
            return False
        return True

    # ---- the runner's clock: a paired bot keeps the gateway on (schedule.runner.Worker) ----

    async def recover(self, now: datetime) -> None:
        """Nothing to settle: updates not yet read wait at Telegram (for 24 hours)."""

    async def tick(self, now: datetime) -> None:
        """Telegram is read by long polling, not on the runner's clock."""

    async def next_due(self) -> datetime | None:
        return None

    def busy(self) -> bool:
        """A message or button is being handled (its reply still to send): an update waits."""
        return bool(self._tasks)

    def stays_on(self) -> bool:
        """The owner can write at any time: a gateway left on for Telegram stays on."""
        return self._token() is not None and bool(self.bot and self.bot.paired)

    # ---- helpers ----

    def _owner_chat(self) -> int | None:
        return self.bot.owner_chat_id if self.bot and self.bot.paired else None

    async def _conversation(self, known: uuid.UUID | None) -> uuid.UUID:
        """The Telegram chat in Enzo, made when there is none (or it was deleted)."""
        if known is not None and await self._service.store.conversation(known) is not None:
            return known
        return await self._service.store.create_conversation(kind="side", title="Telegram")

    async def _chat_for(self, m: Message, *, group: bool) -> uuid.UUID | None:
        bot = self.bot
        if bot is None:
            return None
        if not group:
            conversation = await self._conversation(bot.conversation_id)
            if conversation != bot.conversation_id:
                await self.store.set_conversation(bot.bot_id, conversation)
                self.bot = await self.store.get(bot.bot_id)
            return conversation
        known = await self.store.group(bot.bot_id, m.chat.id)
        if known is not None:
            return known
        title = f"Telegram: {m.chat.title or 'group'}"
        made = await self._service.store.create_conversation(kind="external", title=title)
        await self.store.add_group(bot.bot_id, m.chat.id, made, m.chat.title)
        return made

    async def _new_chat(self, chat_id: int) -> None:
        bot = self.bot
        if bot is None:
            return
        made = await self._service.store.create_conversation(kind="side", title="Telegram")
        await self.store.set_conversation(bot.bot_id, made)
        self.bot = await self.store.get(bot.bot_id)
        await self._say(chat_id, "Started a fresh chat. Enzo still knows what it remembers.")

    async def _stop_chat(self, chat_id: int) -> None:
        bot = self.bot
        if bot is None:
            return
        if chat_id == bot.owner_chat_id:
            conversation = bot.conversation_id
        else:
            conversation = await self.store.group(bot.bot_id, chat_id)
        if conversation is not None and await self._service.stop(conversation):
            log.info("telegram.stopped")

    async def _say(
        self,
        chat_id: int | None,
        text: str,
        *,
        html_: bool = False,
        buttons: list[list[tuple[str, str]]] | None = None,
        reply_to: int | None = None,
    ) -> None:
        if chat_id is None or self.api is None:
            return
        try:
            await self.api.send_message(
                chat_id, text, html=html_, buttons=buttons, reply_to=reply_to
            )
        except TelegramError as exc:
            log.warning("telegram.send_failed", extra={"code": exc.code})

    async def _say_markdown(self, chat_id: int, text: str, *, reply_to: int | None = None) -> None:
        """A reply in Telegram's formatting, piece by piece; a piece Telegram cannot parse goes
        as plain text."""
        api = self.api
        if api is None:
            return
        for i, piece in enumerate(pieces(text)):
            answer = reply_to if i == 0 else None
            try:
                await api.send_message(chat_id, to_html(piece), html=True, reply_to=answer)
            except TelegramError as exc:
                if exc.code != 400:
                    log.warning("telegram.send_failed", extra={"code": exc.code})
                    return
                await self._say(chat_id, piece, reply_to=answer)

    def _in_order(
        self, chat_id: int, job: Callable[[], Awaitable[None]]
    ) -> Coroutine[Any, Any, None]:
        lock = self._locks.setdefault(chat_id, asyncio.Lock())

        async def run() -> None:
            async with lock:
                await job()

        return run()

    def _spawn(self, work: Coroutine[Any, Any, None]) -> None:
        async def guarded() -> None:
            try:
                await work
            except asyncio.CancelledError:
                raise
            except Exception:  # one message that breaks must never stop the bot
                log.exception("telegram.handler_failed")

        task = asyncio.get_running_loop().create_task(guarded())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def settle(self) -> None:
        """Tests: wait until every message and button taken so far is handled."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)


def _key(conversation: uuid.UUID) -> str:
    """A chat id short enough for a button (Telegram allows 64 bytes of data)."""
    return base64.urlsafe_b64encode(conversation.bytes).decode().rstrip("=")


def _unkey(key: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(bytes=base64.urlsafe_b64decode(key + "=="))
    except ValueError:
        return None


def _mention(username: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![\w@])@{re.escape(username)}\b", re.IGNORECASE)


def _command(text: str, username: str | None) -> str | None:
    m = re.match(r"^/([a-z]+)(?:@(\w+))?(?:\s|$)", text.strip(), re.IGNORECASE)
    if m is None:
        return None
    if m.group(2) and (username is None or m.group(2).lower() != username.lower()):
        return None  # a command for another bot
    return m.group(1).lower()


def _name(user: User) -> str:
    name = user.first_name or "someone"
    return f"{name} (@{user.username})" if user.username else name
