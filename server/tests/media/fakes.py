"""A fake OpenAI and xAI over HTTP (the real request and response shapes, read 2026-11-30)."""

import base64
import io
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx2
import openai
from PIL import Image

from enzo.brain.config import MediaConfig


def picture(fmt: str = "PNG", size: tuple[int, int] = (64, 48)) -> bytes:
    im = Image.new("RGB", size, (30, 120, 200))
    im.paste((250, 200, 40), (10, 10, 30, 30))
    out = io.BytesIO()
    im.save(out, fmt)
    return out.getvalue()


VIDEO = b"\x00\x00\x00\x18ftypmp42fake-video-bytes"


@dataclass
class FakeProviders:
    """Answers like the providers do; ``mode`` picks a failure."""

    mode: str = "ok"
    requests: list[httpx2.Request] = field(default_factory=list)
    polls: int = 0
    pending_polls: int = 1
    video_done: dict[str, Any] = field(default_factory=dict)

    def handler(self, request: httpx2.Request) -> httpx2.Response:  # noqa: PLR0911 - one per route
        self.requests.append(request)
        path = request.url.path
        if self.mode == "auth":
            return httpx2.Response(401, json={"error": {"message": "Incorrect API key"}})
        if path.endswith("/images/generations"):
            return self._image(request)
        if path.endswith("/videos/generations"):
            return httpx2.Response(200, json={"request_id": "req-1"})
        if path.endswith("/videos/req-1"):
            self.polls += 1
            if self.polls <= self.pending_polls:
                return httpx2.Response(200, json={"status": "pending", "progress": 40})
            if self.mode == "video_failed":
                return httpx2.Response(
                    200,
                    json={
                        "status": "failed",
                        "error": {"code": "internal_error", "message": "engine fell over"},
                    },
                )
            return httpx2.Response(
                200,
                json={
                    "status": "done",
                    "model": "grok-imagine-video-1.5-lite",
                    "video": {
                        "url": "https://vidgen.x.ai/abc/video.mp4",
                        "duration": 6,
                        "respect_moderation": self.mode != "video_blocked",
                    },
                    "usage": {"cost_in_usd_ticks": 1_200_000_000},
                    **self.video_done,
                },
            )
        if request.url.host == "vidgen.x.ai":
            return httpx2.Response(200, content=VIDEO)
        return httpx2.Response(404, json={"error": {"message": "no such path"}})

    def _image(self, request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        if self.mode == "blocked":
            return httpx2.Response(
                400,
                json={
                    "error": {
                        "type": "image_generation_user_error",
                        "code": "moderation_blocked",
                        "message": "Your request was rejected by the safety system.",
                        "moderation_details": {"moderation_stage": "input", "categories": []},
                    }
                },
            )
        if request.url.host == "api.x.ai":
            return httpx2.Response(
                200,
                json={
                    "data": [
                        {
                            "b64_json": base64.b64encode(picture("JPEG")).decode(),
                            "mime_type": "image/jpeg",
                        }
                    ],
                    "usage": {"cost_in_usd_ticks": 400_000_000},
                },
            )
        fmt = "JPEG" if body.get("output_format") == "jpeg" else "PNG"
        return httpx2.Response(
            200,
            json={
                "created": 1,
                "data": [{"b64_json": base64.b64encode(picture(fmt)).decode()}],
                "usage": {
                    "input_tokens": 20,
                    "input_tokens_details": {"text_tokens": 20, "image_tokens": 0},
                    "output_tokens": 1056,
                    "total_tokens": 1076,
                },
            },
        )

    def client_for(self) -> Callable[[MediaConfig, str], openai.AsyncOpenAI]:
        def build(cfg: MediaConfig, key: str) -> openai.AsyncOpenAI:
            return openai.AsyncOpenAI(
                api_key=key,
                base_url=cfg.base_url,
                max_retries=0,
                http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(self.handler)),
            )

        return build

    def http(self) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(transport=httpx2.MockTransport(self.handler))

    def bodies(self) -> list[dict[str, Any]]:
        return [json.loads(r.content) for r in self.requests if r.method == "POST"]
