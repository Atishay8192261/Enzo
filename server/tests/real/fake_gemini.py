"""Gemini's side of a call, by the same simple rules as the other stand-in (tests/app/model.py):
it tries the adapter, the meter and the scripts, and proves nothing about Gemini or Enzo."""

import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from tests.app import model

#: How big the prompts were, in characters: what a call costs depends on little else.
SIZES: list[int] = []


def _as_sent_to_openai(body: dict[str, Any]) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    for content in body["contents"]:
        for part in content["parts"]:
            if call := part.get("functionCall"):
                items.append({"type": "function_call", "name": call["name"]})
            elif "text" in part and content["role"] == "user":
                items.append({"role": "user", "content": part["text"]})
    declared = [d for t in body.get("tools", []) for d in t["functionDeclarations"]]
    return {"input": items, "tools": declared}


def _reply(body: dict[str, Any]) -> dict[str, Any]:
    item = model.answer(_as_sent_to_openai(body))
    if item["type"] == "function_call":
        call = {"name": item["name"], "args": json.loads(item["arguments"])}
        parts = [{"functionCall": call, "thoughtSignature": "signed"}]
    else:
        parts = [{"text": item["content"][0]["text"]}]
    size = len(json.dumps(body))
    SIZES.append(size)
    usage = {"promptTokenCount": size // 4, "candidatesTokenCount": 60, "thoughtsTokenCount": 200}
    candidate = {"content": {"role": "model", "parts": parts}, "finishReason": "STOP"}
    return {"candidates": [candidate], "usageMetadata": usage, "modelVersion": "scripted"}


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        """Quiet."""

    def do_GET(self) -> None:
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"{}")

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        if ":countTokens" in self.path:
            sent = json.dumps({"totalTokens": len(json.dumps(body)) // 4})
        else:
            sent = f"data: {json.dumps(_reply(body))}\r\n\r\n"
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        self.wfile.write(sent.encode())


@contextmanager
def serve() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
