"""A stand-in for a provider's Responses API, so the whole app runs with no account and no cost.

It answers by simple rules on the last thing the user said. ``tool <name> <json>`` calls that
tool, loading its toolbox first as a real model has to; ``slowly tool …`` waits for
``GO_ON``. It proves the app around a model, never what a real model would say.
"""

import contextlib
import json
import re
import threading
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

#: Set by the test once all it sends while Enzo works is there.
GO_ON = threading.Event()

TABLE = """Two kettles fit.

| Item | Price | Rating | Notes |
|---|---:|:---:|---|
| Kettle A | $39.00 | 4.6 | Quiet, 1.7 L, steel |
| Kettle B with a rather long product name | $45.50 | 4.4 | Fast boil |

```python
def hello(name: str) -> str:
    return f"Hello, {name}! This line is long enough to need some sideways scrolling."
```"""


def _said(items: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    """The user's last words, and what happened since."""
    last = max(i for i, item in enumerate(items) if item.get("role") == "user")
    content = items[last]["content"]
    if not isinstance(content, str):
        content = next(p["text"] for p in content if p["type"] == "input_text")
    return content.strip(), items[last + 1 :]


def size(_body: dict[str, Any]) -> int:
    """How long a prompt is, for Enzo's own count: short, whatever it holds."""
    return 1000


def _boxes(tools: list[dict[str, Any]]) -> dict[str, str]:
    """Each tool's toolbox, read from what ``load_tools`` tells the model."""
    says = next((t["description"] for t in tools if t.get("name") == "load_tools"), "")
    found = re.findall(r"^- ([\w-]+): .*\(([\w, -]+)\)$", says, re.MULTILINE)
    return {tool: box for box, names in found for tool in names.split(", ")}


def answer(body: dict[str, Any]) -> dict[str, Any]:
    """The one output item to reply with: words, or a tool call."""
    said, since = _said(body["input"])
    tools = body.get("tools") or []
    asked = re.fullmatch(r"(?:slowly )?tool (\w+) (\{.*\})", said, re.DOTALL)
    calls = [i["name"] for i in since if i.get("type") == "function_call"]
    if asked and asked[1] not in calls:
        name, arguments = asked[1], asked[2]
        if name not in {t.get("name") for t in tools}:
            name, arguments = "load_tools", json.dumps({"toolboxes": [_boxes(tools)[name]]})
        return {
            "type": "function_call",
            "id": f"fc_{uuid.uuid4().hex}",
            "call_id": f"call_{uuid.uuid4().hex}",
            "name": name,
            "arguments": arguments,
            "status": "completed",
        }
    text = "Done with that." if asked else TABLE if "table" in said else f"You said: {said}"
    if "long story" in said:
        text = " ".join(f"Sentence {n} of a long story." for n in range(1, 60))
    return {
        "type": "message",
        "id": f"msg_{uuid.uuid4().hex}",
        "role": "assistant",
        "status": "completed",
        "content": [{"type": "output_text", "text": text, "annotations": []}],
    }


def events(item: dict[str, Any], model: str) -> Iterator[dict[str, Any]]:
    whole = {
        "id": f"resp_{uuid.uuid4().hex}",
        "object": "response",
        "created_at": 0,
        "model": model,
        "status": "completed",
        "output": [item],
        "parallel_tool_calls": True,
        "tool_choice": "auto",
        "tools": [],
        "incomplete_details": None,
        "error": None,
        "usage": {
            "input_tokens": 1000,
            "input_tokens_details": {"cached_tokens": 0},
            "output_tokens": 100,
            "output_tokens_details": {"reasoning_tokens": 0},
            "total_tokens": 1100,
        },
    }
    yield {
        "type": "response.created",
        "response": {**whole, "status": "in_progress", "output": []},
    }
    yield {"type": "response.output_item.added", "output_index": 0, "item": item}
    if item["type"] == "message":
        for words in item["content"][0]["text"].splitlines(keepends=True):
            for sentence in re.findall(r".*?\. |.+", words, re.DOTALL) or [words]:
                yield {
                    "type": "response.output_text.delta",
                    "item_id": item["id"],
                    "output_index": 0,
                    "content_index": 0,
                    "delta": sentence,
                    "logprobs": [],
                }
    yield {"type": "response.output_item.done", "output_index": 0, "item": item}
    yield {"type": "response.completed", "response": whole}


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        """Quiet."""

    def do_GET(self) -> None:
        """``/models``: how Enzo checks a key. One holding "wrong" is refused."""
        if "wrong" in (self.headers.get("authorization") or ""):
            self._send(401, b'{"error":{"message":"no such key"}}')
        else:
            self._send(200, b'{"object":"list","data":[]}')

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        if self.path.endswith("/input_tokens"):
            counted = {"object": "response.input_tokens", "input_tokens": size(body)}
            self._send(200, json.dumps(counted).encode())
            return
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        if _said(body["input"])[0].startswith("slowly "):
            GO_ON.wait(60)  # so that something can be sent meanwhile, however slow the computer
        # A long story takes seconds, sentence by sentence, so it can be stopped on the way.
        with contextlib.suppress(OSError):  # the reader stopped listening
            for n, e in enumerate(events(answer(body), body["model"])):
                data = json.dumps({**e, "sequence_number": n})
                self.wfile.write(f"event: {e['type']}\ndata: {data}\n\n".encode())
                if n > 20:
                    time.sleep(0.1)

    def _send(self, code: int, body: bytes, kind: str = "application/json") -> None:
        self.send_response(code)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@contextmanager
def serve() -> Iterator[str]:
    """The stand-in's address."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/v1"
    finally:
        server.shutdown()
        server.server_close()
