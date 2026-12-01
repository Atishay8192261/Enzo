"""A thin client for the Telegram Bot API (https://core.telegram.org/bots/api, Bot API 10.5).

Hand-built on httpx (ADR 0046): a handful of methods, each one HTTPS request. The bot token is
part of every URL, so nothing here ever puts a URL, a request or an httpx error message into an
exception or a log line: errors carry the method, Telegram's code and its description only.

Telegram's limits (bots FAQ, read 2026-11-30): about one message a second in one chat, 20 a
minute in a group. Sends are spaced per chat; a 429 waits its ``retry_after`` and tries again.
"""

import asyncio
import json
import logging
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx2
from pydantic import BaseModel, ConfigDict, Field

log = logging.getLogger("enzo.telegram")

DEFAULT_BASE = "https://api.telegram.org"
#: Long polling: Telegram holds getUpdates open this long when nothing is new.
POLL_S = 50
#: The most text one message holds (after entities are parsed).
MAX_TEXT = 4096
#: Bots may download files up to 20 MB (getFile).
MAX_DOWNLOAD = 20 * 2**20
#: Seconds between messages in one chat: private chats and groups (20 a minute).
SPACING_PRIVATE_S = 1.0
SPACING_GROUP_S = 3.0
#: A 429 is waited out and retried this many times; a network drop on a send too.
SEND_TRIES = 3


class TelegramError(Exception):
    """Telegram said no (``ok: false``), or could not be reached (``code`` 0)."""

    def __init__(
        self, method: str, code: int, description: str, *, retry_after: int | None = None
    ) -> None:
        super().__init__(f"{method}: {code} {description}")
        self.method = method
        self.code = code
        self.description = description
        self.retry_after = retry_after

    @property
    def unreachable(self) -> bool:
        return self.code == 0


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)


class User(_Model):
    id: int
    is_bot: bool = False
    first_name: str = ""
    username: str | None = None


class Chat(_Model):
    id: int
    #: "private", "group", "supergroup" or "channel".
    type: str
    title: str | None = None
    username: str | None = None
    first_name: str | None = None


class PhotoSize(_Model):
    file_id: str
    width: int
    height: int
    file_size: int | None = None


class Document(_Model):
    file_id: str
    file_name: str | None = None
    mime_type: str | None = None
    file_size: int | None = None


class Message(_Model):
    message_id: int
    sender: User | None = Field(default=None, alias="from")
    chat: Chat
    date: int = 0
    text: str | None = None
    caption: str | None = None
    photo: list[PhotoSize] | None = None
    document: Document | None = None
    reply_to_message: "Message | None" = None

    @property
    def words(self) -> str:
        return self.text if self.text is not None else (self.caption or "")


class CallbackQuery(_Model):
    id: str
    sender: User = Field(alias="from")
    #: The bot's message the button was on (only what Enzo needs: its chat and id).
    message: dict[str, Any] | None = None
    data: str | None = None


class GenerationStopped(_Model):
    chat: Chat
    draft_id: int


class Update(_Model):
    update_id: int
    message: Message | None = None
    callback_query: CallbackQuery | None = None
    stopped_message_generation: GenerationStopped | None = None


class BotApi:
    """One bot's Bot API, on a shared HTTP client."""

    def __init__(
        self,
        token: str,
        http: httpx2.AsyncClient,
        *,
        base: str = DEFAULT_BASE,
        spacing: tuple[float, float] = (SPACING_PRIVATE_S, SPACING_GROUP_S),
    ) -> None:
        self._token = token
        self._http = http
        self._base = base.rstrip("/")
        self._spacing = spacing
        self._last_sent: dict[int, float] = {}
        self._locks: dict[int, asyncio.Lock] = {}

    async def call(
        self,
        method: str,
        params: Mapping[str, Any] | None = None,
        *,
        files: Mapping[str, tuple[str, bytes, str]] | None = None,
        wait_s: float = 30.0,
    ) -> Any:  # noqa: ANN401 - each method's own JSON result
        """One request. Raises ``TelegramError``; never says the URL (it holds the token)."""
        url = f"{self._base}/bot{self._token}/{method}"
        try:
            if files:
                data = {k: _form(v) for k, v in (params or {}).items() if v is not None}
                response = await self._http.post(url, data=data, files=files, timeout=wait_s)
            else:
                body = {k: v for k, v in (params or {}).items() if v is not None}
                response = await self._http.post(url, json=body, timeout=wait_s)
        except httpx2.HTTPError as exc:
            raise TelegramError(method, 0, type(exc).__name__) from None
        try:
            payload = response.json()
        except ValueError:
            raise TelegramError(method, response.status_code, "not a Bot API answer") from None
        if not isinstance(payload, dict):
            raise TelegramError(method, response.status_code, "not a Bot API answer")
        if payload.get("ok") is True:
            return payload.get("result")
        params_out = payload.get("parameters") or {}
        raise TelegramError(
            method,
            int(payload.get("error_code") or response.status_code),
            str(payload.get("description") or "no description"),
            retry_after=params_out.get("retry_after") if isinstance(params_out, dict) else None,
        )

    async def send(
        self,
        method: str,
        chat_id: int,
        params: Mapping[str, Any],
        *,
        files: Mapping[str, tuple[str, bytes, str]] | None = None,
        wait_s: float = 30.0,
    ) -> Any:  # noqa: ANN401 - each method's own JSON result
        """A message to a chat: spaced from the last one there, a 429 waited out, a network
        drop retried (a few times)."""
        lock = self._locks.setdefault(chat_id, asyncio.Lock())
        async with lock:
            for attempt in range(SEND_TRIES):
                await self._space(chat_id)
                try:
                    return await self.call(
                        method, {"chat_id": chat_id, **params}, files=files, wait_s=wait_s
                    )
                except TelegramError as exc:
                    if attempt == SEND_TRIES - 1:
                        raise
                    if exc.code == 429:
                        await asyncio.sleep(min(float(exc.retry_after or 1), 60.0))
                    elif exc.unreachable or exc.code >= 500:
                        await asyncio.sleep(2.0 * (attempt + 1))
                    else:
                        raise
                finally:
                    self._last_sent[chat_id] = time.monotonic()
        return None  # pragma: no cover - the loop returns or raises

    async def _space(self, chat_id: int) -> None:
        gap = self._spacing[1] if chat_id < 0 else self._spacing[0]
        last = self._last_sent.get(chat_id)
        if last is not None:
            wait = gap - (time.monotonic() - last)
            if wait > 0:
                await asyncio.sleep(wait)

    # ---- the methods Enzo uses ----

    async def get_me(self) -> User:
        return User.model_validate(await self.call("getMe"))

    async def delete_webhook(self) -> None:
        """getUpdates does not work while a webhook is set (pending updates are kept)."""
        await self.call("deleteWebhook", {"drop_pending_updates": False})

    async def get_updates(self, offset: int | None, poll_s: int = POLL_S) -> list[Update]:
        result = await self.call(
            "getUpdates",
            {
                "offset": offset,
                "timeout": poll_s,
                "allowed_updates": ["message", "callback_query", "stopped_message_generation"],
            },
            wait_s=poll_s + 15,
        )
        return [Update.model_validate(u) for u in result or []]

    async def set_commands(self, commands: list[tuple[str, str]]) -> None:
        await self.call(
            "setMyCommands",
            {"commands": [{"command": c, "description": d} for c, d in commands]},
        )

    async def send_message(
        self,
        chat_id: int,
        text: str,
        *,
        html: bool = False,
        buttons: list[list[tuple[str, str]]] | None = None,
        reply_to: int | None = None,
    ) -> int:
        """Send; returns the message id. ``buttons``: rows of (label, callback data)."""
        params: dict[str, Any] = {
            "text": text,
            "parse_mode": "HTML" if html else None,
            "link_preview_options": {"is_disabled": True},
        }
        if buttons:
            params["reply_markup"] = keyboard(buttons)
        if reply_to is not None:
            params["reply_parameters"] = {
                "message_id": reply_to,
                "allow_sending_without_reply": True,
            }
        sent = await self.send("sendMessage", chat_id, params)
        return int(sent["message_id"]) if isinstance(sent, dict) else 0

    async def send_draft(self, chat_id: int, draft_id: int, text: str) -> None:
        """Stream a reply as it is written (private chats; a 30-second preview each time)."""
        await self.send(
            "sendMessageDraft",
            chat_id,
            {"draft_id": draft_id, "text": text, "can_stop": True},
        )

    async def edit_text(
        self, chat_id: int, message_id: int, text: str, *, html: bool = False
    ) -> None:
        await self.send(
            "editMessageText",
            chat_id,
            {
                "message_id": message_id,
                "text": text,
                "parse_mode": "HTML" if html else None,
                "link_preview_options": {"is_disabled": True},
            },
        )

    async def drop_buttons(self, chat_id: int, message_id: int) -> None:
        """A card that was answered keeps its words and loses its buttons."""
        await self.call("editMessageReplyMarkup", {"chat_id": chat_id, "message_id": message_id})

    async def answer_callback(self, callback_id: str, text: str | None = None) -> None:
        await self.call("answerCallbackQuery", {"callback_query_id": callback_id, "text": text})

    async def typing(self, chat_id: int) -> None:
        await self.call("sendChatAction", {"chat_id": chat_id, "action": "typing"})

    async def send_document(self, chat_id: int, path: Path, caption: str | None = None) -> None:
        data = await asyncio.to_thread(path.read_bytes)
        await self.send(
            "sendDocument",
            chat_id,
            {"caption": caption},
            files={"document": (path.name, data, "application/octet-stream")},
            wait_s=120.0,
        )

    async def download(self, file_id: str, limit: int = MAX_DOWNLOAD) -> bytes:
        """A file someone sent (getFile, then its link). Refused past ``limit`` bytes."""
        info = await self.call("getFile", {"file_id": file_id})
        path = info.get("file_path") if isinstance(info, dict) else None
        size = info.get("file_size") if isinstance(info, dict) else None
        if not isinstance(path, str) or not path:
            raise TelegramError("getFile", 400, "the file cannot be downloaded")
        if isinstance(size, int) and size > limit:
            raise TelegramError("getFile", 413, "the file is too big")
        chunks: list[bytes] = []
        got = 0
        try:
            url = f"{self._base}/file/bot{self._token}/{path}"
            async with self._http.stream("GET", url, timeout=60.0) as response:
                if response.status_code != httpx2.codes.OK:
                    raise TelegramError("file", response.status_code, "download failed")
                async for chunk in response.aiter_bytes():
                    got += len(chunk)
                    if got > limit:
                        raise TelegramError("file", 413, "the file is too big")
                    chunks.append(chunk)
        except httpx2.HTTPError as exc:
            raise TelegramError("file", 0, type(exc).__name__) from None
        return b"".join(chunks)


def keyboard(rows: list[list[tuple[str, str]]]) -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [{"text": label, "callback_data": data} for label, data in row] for row in rows
        ]
    }


def _form(value: object) -> str:
    return value if isinstance(value, str) else json.dumps(value)


async def check_token(
    token: str, *, base: str | None = None, http: httpx2.AsyncClient | None = None
) -> None:
    """Is this a working bot token? (getMe: read-only.) Raises the canonical errors, never the
    token."""
    from enzo.brain.errors import (  # noqa: PLC0415 - only the account check needs them
        AuthError,
        ProviderConnectionError,
        ProviderServerError,
        RateLimitError,
    )
    from enzo.config import Settings  # noqa: PLC0415

    ctx = {"provider": "telegram", "model": "-"}
    if ":" not in token.strip():
        raise AuthError("this is not a bot token (it looks like 123456:ABC…)", **ctx)
    client = http or httpx2.AsyncClient(timeout=httpx2.Timeout(15.0))
    try:
        await BotApi(token.strip(), client, base=base or Settings().telegram_api).get_me()
    except TelegramError as exc:
        if exc.unreachable:
            raise ProviderConnectionError("could not reach Telegram", **ctx) from None
        if exc.code in (401, 404):
            raise AuthError("Telegram rejected this bot token", **ctx) from None
        if exc.code == 429:
            raise RateLimitError("Telegram asked to slow down", **ctx) from None
        raise ProviderServerError(f"Telegram answered {exc.code}", **ctx) from None
    finally:
        if http is None:
            await client.aclose()
