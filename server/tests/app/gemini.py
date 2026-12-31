"""Gemini's side of a call, by the same simple rules as ``model.py``: it proves the app around
Gemini, never what Gemini would say. The meaning of each field is Google's own (its API's
discovery document, revision 20261223)."""

import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from tests.app import model

#: Every call it got: the model asked, and the body.
CALLS: list[tuple[str, dict[str, Any]]] = []


def _as_sent_to_openai(body: dict[str, Any]) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    for content in body["contents"]:
        parts = content["parts"]
        if content["role"] == "user":  # the words come first, what Enzo adds after them
            words = [p["text"] for p in parts if "text" in p][:1]
            items += [{"role": "user", "content": w} for w in words]
        else:
            calls = [p["functionCall"]["name"] for p in parts if "functionCall" in p]
            items += [{"type": "function_call", "name": name} for name in calls]
    declared = [d for t in body.get("tools", []) for d in t["functionDeclarations"]]
    return {"input": items, "tools": declared}


def _reply(body: dict[str, Any], name: str) -> dict[str, Any]:
    item = model.answer(_as_sent_to_openai(body))
    if item["type"] == "function_call":
        call = {"name": item["name"], "args": json.loads(item["arguments"]), "id": item["call_id"]}
        parts = [{"functionCall": call, "thoughtSignature": "c2lnbmVk"}]
    else:
        parts = [{"text": item["content"][0]["text"]}]
    return {
        "candidates": [{"content": {"role": "model", "parts": parts}, "finishReason": "STOP"}],
        "usageMetadata": {
            "promptTokenCount": 1000,
            "candidatesTokenCount": 60,
            "thoughtsTokenCount": 40,
        },
        "modelVersion": name,
    }


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        """Quiet."""

    def do_GET(self) -> None:
        """``/models``: how Enzo checks a key. One holding "wrong" is refused as Google does it."""
        if "wrong" in (self.headers.get("x-goog-api-key") or ""):
            why = [{"@type": "google.rpc.ErrorInfo", "reason": "API_KEY_INVALID"}]
            error = {"code": 400, "message": "API key not valid.", "details": why}
            self._send(400, json.dumps({"error": error}))
        else:
            self._send(200, '{"models": []}')

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        name, _, act = self.path.split("/models/")[1].partition("?")[0].partition(":")
        if act == "countTokens":
            self._send(200, '{"totalTokens": 1000}')
            return
        CALLS.append((name, body))
        self._send(200, f"data: {json.dumps(_reply(body, name))}\r\n\r\n", "text/event-stream")

    def _send(self, code: int, body: str, kind: str = "application/json") -> None:
        self.send_response(code)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(body.encode())))
        self.end_headers()
        self.wfile.write(body.encode())


@contextmanager
def serve() -> Iterator[str]:
    """The stand-in's address."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/v1beta"
    finally:
        server.shutdown()
        server.server_close()
