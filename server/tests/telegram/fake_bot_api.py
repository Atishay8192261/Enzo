"""A fake Telegram Bot API over HTTP, with the request and response shapes of the real one
(core.telegram.org/bots/api, Bot API 10.5): ``{"ok": true, "result": …}`` or ``{"ok": false,
"error_code": …, "description": …, "parameters": {"retry_after": …}}``.

Tests drive it like Telegram would: people write (``says``), press buttons (``presses``), and
the bot's calls are recorded (``sent``). It serves the same app over a real port for live checks
(``python -I fake_bot_api.py <port> <token>``).
"""

import asyncio
import contextlib
import itertools
import json
import sys
import time
from dataclasses import dataclass, field
from typing import Any

import httpx2
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

BOT: dict[str, Any] = {
    "id": 7000001,
    "is_bot": True,
    "first_name": "Enzo",
    "username": "enzo_test_bot",
}
OWNER: dict[str, Any] = {"id": 111, "is_bot": False, "first_name": "Ana", "username": "ana"}
STRANGER: dict[str, Any] = {"id": 999, "is_bot": False, "first_name": "Eve", "username": "eve"}
GROUP: dict[str, Any] = {"id": -100500, "type": "supergroup", "title": "Book club"}


def private(user: dict[str, Any]) -> dict[str, Any]:
    return {"id": user["id"], "type": "private", "first_name": user["first_name"]}


@dataclass
class Call:
    method: str
    params: dict[str, Any]
    files: dict[str, bytes] = field(default_factory=dict)


class FakeBotApi:
    def __init__(self, token: str) -> None:
        self.token = token
        self.updates: list[dict[str, Any]] = []
        #: Updates confirmed by an offset: like Telegram, served again until confirmed.
        self.confirmed = 0
        self.calls: list[Call] = []
        self.files: dict[str, bytes] = {}
        self.failures: dict[str, list[tuple[int, str, int | None]]] = {}
        self.offline = False
        self.webhook = True
        self._ids = itertools.count(1)
        self._update_ids = itertools.count(500)
        self._new = asyncio.Event()
        #: Set to an unset event: sendMessage waits for it (a reply still on its way).
        self.gate: asyncio.Event | None = None
        #: Texts whose sendMessage finished (``calls`` records them as they start).
        self.delivered: list[str] = []
        self.app = Starlette(
            routes=[
                Route("/bot{token}/{method}", self._method, methods=["GET", "POST"]),
                Route("/file/bot{token}/{path:path}", self._file),
            ]
        )

    # ---- what people do ----

    def says(
        self,
        user: dict[str, Any],
        text: str = "",
        *,
        chat: dict[str, Any] | None = None,
        reply_to: dict[str, Any] | None = None,
        photo: bytes | None = None,
        document: tuple[str, str, bytes] | None = None,
    ) -> dict[str, Any]:
        message: dict[str, Any] = {
            "message_id": next(self._ids),
            "from": user,
            "chat": chat or private(user),
            "date": int(time.time()),
        }
        if photo is not None:
            fid = f"photo-{len(self.files)}"
            self.files[fid] = photo
            message["photo"] = [
                {"file_id": f"{fid}-s", "file_unique_id": "s", "width": 90, "height": 60},
                {
                    "file_id": fid,
                    "file_unique_id": "u",
                    "width": 1280,
                    "height": 853,
                    "file_size": len(photo),
                },
            ]
            message["caption"] = text
        elif document is not None:
            name, mime, data = document
            fid = f"doc-{len(self.files)}"
            self.files[fid] = data
            message["document"] = {
                "file_id": fid,
                "file_unique_id": "d",
                "file_name": name,
                "mime_type": mime,
                "file_size": len(data),
            }
            message["caption"] = text
        else:
            message["text"] = text
        if reply_to is not None:
            message["reply_to_message"] = reply_to
        self._push({"message": message})
        return message

    def presses(self, user: dict[str, Any], card: dict[str, Any], data: str) -> None:
        self._push(
            {
                "callback_query": {
                    "id": f"cb{next(self._ids)}",
                    "from": user,
                    "message": card,
                    "chat_instance": "ci",
                    "data": data,
                }
            }
        )

    def stops(self, user: dict[str, Any], draft_id: int) -> None:
        self._push({"stopped_message_generation": {"chat": private(user), "draft_id": draft_id}})

    def fail(
        self, method: str, code: int, description: str, retry_after: int | None = None
    ) -> None:
        self.failures.setdefault(method, []).append((code, description, retry_after))

    def _push(self, update: dict[str, Any]) -> None:
        self.updates.append({"update_id": next(self._update_ids), **update})
        self._new.set()

    # ---- what the bot did ----

    def sent(self, method: str = "sendMessage", chat: int | None = None) -> list[dict[str, Any]]:
        return [
            c.params
            for c in self.calls
            if c.method == method and (chat is None or c.params.get("chat_id") == chat)
        ]

    def texts(self, chat: int) -> list[str]:
        return [str(p["text"]) for p in self.sent("sendMessage", chat)]

    def cards(self, chat: int) -> list[tuple[dict[str, Any], list[str]]]:
        """Messages with buttons: (the message as Telegram would hand it back, button data)."""
        out = []
        for i, p in enumerate(self.sent("sendMessage", chat)):
            rows = (p.get("reply_markup") or {}).get("inline_keyboard") or []
            data = [b["callback_data"] for row in rows for b in row]
            if data:
                card = {"message_id": 10_000 + i, "chat": {"id": chat, "type": "private"}}
                out.append((card, data))
        return out

    # ---- the HTTP side ----

    async def _method(self, request: Request) -> Response:
        if request.path_params["token"] != self.token:
            return _error(401, "Unauthorized")
        method = request.path_params["method"]
        files: dict[str, bytes] = {}
        if request.headers.get("content-type", "").startswith("multipart/"):
            params: dict[str, Any] = {}
            async with request.form() as form:
                for key, value in form.multi_items():
                    if isinstance(value, str):
                        params[key] = _maybe_json(value)
                    else:
                        files[key] = await value.read()
        else:
            raw = await request.body()
            params = json.loads(raw) if raw else {}
        self.calls.append(Call(method, params, files))
        if queued := self.failures.get(method):
            code, description, retry_after = queued.pop(0)
            return _error(code, description, retry_after)
        handler = getattr(self, f"_m_{method}", None)
        if handler is None:
            return _error(404, "Not Found: method not found")
        result = await handler(params)
        if isinstance(result, Response):
            return result
        return JSONResponse({"ok": True, "result": result})

    async def _m_getMe(self, _p: dict[str, Any]) -> Any:  # noqa: N802 - named after the Bot API method
        return BOT

    async def _m_deleteWebhook(self, _p: dict[str, Any]) -> Any:  # noqa: N802 - named after the Bot API method
        self.webhook = False
        return True

    async def _m_setMyCommands(self, _p: dict[str, Any]) -> Any:  # noqa: N802 - named after the Bot API method
        return True

    async def _m_getUpdates(self, p: dict[str, Any]) -> Any:  # noqa: N802 - named after the Bot API method
        if self.webhook:
            return _error(409, "Conflict: can't use getUpdates method while webhook is active")
        offset = int(p.get("offset") or 0)
        if offset:
            self.confirmed = max(self.confirmed, offset)
        deadline = time.monotonic() + float(p.get("timeout") or 0)
        while True:
            ready = [u for u in self.updates if u["update_id"] >= max(self.confirmed, offset)]
            if ready or time.monotonic() >= deadline:
                return ready[: int(p.get("limit") or 100)]
            self._new.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._new.wait(), deadline - time.monotonic())

    async def _m_sendMessage(self, p: dict[str, Any]) -> Any:  # noqa: N802 - named after the Bot API method
        if not str(p.get("text") or "").strip():
            return _error(400, "Bad Request: message text is empty")
        if p.get("parse_mode") == "HTML" and "<unclosed" in str(p["text"]):
            return _error(400, "Bad Request: can't parse entities")
        if self.gate is not None:
            await self.gate.wait()
        self.delivered.append(str(p["text"]))
        return {
            "message_id": next(self._ids),
            "from": BOT,
            "chat": {"id": p["chat_id"], "type": "private" if p["chat_id"] > 0 else "supergroup"},
            "date": int(time.time()),
            "text": p["text"],
        }

    async def _m_sendMessageDraft(self, p: dict[str, Any]) -> Any:  # noqa: N802 - named after the Bot API method
        if int(p.get("chat_id", 0)) < 0:
            return _error(400, "Bad Request: drafts are for private chats")
        return True

    async def _m_sendChatAction(self, _p: dict[str, Any]) -> Any:  # noqa: N802 - named after the Bot API method
        return True

    async def _m_answerCallbackQuery(self, _p: dict[str, Any]) -> Any:  # noqa: N802 - named after the Bot API method
        return True

    async def _m_editMessageReplyMarkup(self, _p: dict[str, Any]) -> Any:  # noqa: N802 - named after the Bot API method
        return True

    async def _m_sendDocument(self, p: dict[str, Any]) -> Any:  # noqa: N802 - named after the Bot API method
        return {"message_id": next(self._ids), "chat": {"id": p["chat_id"]}, "date": 0}

    async def _m_getFile(self, p: dict[str, Any]) -> Any:  # noqa: N802 - named after the Bot API method
        fid = str(p["file_id"])
        if fid not in self.files:
            return _error(400, "Bad Request: invalid file_id")
        return {
            "file_id": fid,
            "file_unique_id": "u",
            "file_size": len(self.files[fid]),
            "file_path": f"photos/{fid}.jpg",
        }

    async def _file(self, request: Request) -> Response:
        if request.path_params["token"] != self.token:
            return Response(status_code=401)
        fid = request.path_params["path"].split("/")[-1].rsplit(".", 1)[0]
        data = self.files.get(fid)
        return Response(data, media_type="image/jpeg") if data else Response(status_code=404)

    # ---- an HTTP client that reaches it (and drops like a network when ``offline``) ----

    def client(self) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(transport=_Transport(self), base_url="http://telegram.test")


class _Transport(httpx2.AsyncBaseTransport):
    def __init__(self, fake: FakeBotApi) -> None:
        self._fake = fake
        self._asgi = httpx2.ASGITransport(app=fake.app)

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        if self._fake.offline:
            await asyncio.sleep(0.01)
            msg = "network is unreachable"
            raise httpx2.ConnectError(msg, request=request)
        return await self._asgi.handle_async_request(request)


def _error(code: int, description: str, retry_after: int | None = None) -> JSONResponse:
    body: dict[str, Any] = {"ok": False, "error_code": code, "description": description}
    if retry_after is not None:
        body["parameters"] = {"retry_after": retry_after}
    return JSONResponse(body, status_code=code)


def _maybe_json(value: str) -> Any:
    try:
        return json.loads(value)
    except ValueError:
        return value


if __name__ == "__main__":
    import uvicorn

    port, token = int(sys.argv[1]), sys.argv[2]
    uvicorn.run(FakeBotApi(token).app, host="127.0.0.1", port=port, log_level="warning")
