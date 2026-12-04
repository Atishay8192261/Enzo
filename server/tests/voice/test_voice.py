"""Voice notes become text with the user's own OpenAI key, recorded with what they cost
(ADR 0052). OpenAI is faked over HTTP with the real request and reply shapes (read 2026-12-04)."""

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

import httpx2
import openai
import pytest
from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from enzo.brain.config import VoiceConfig, load_config
from enzo.gateway.voice import voice_routes
from enzo.store.repository import Store
from enzo.store.schema import VoiceNoteRow
from enzo.voice import MAX_BYTES, Voice, audio_type
from tests.fakes import fake_key

WEBM = b"\x1a\x45\xdf\xa3" + b"\x00" * 64  # how Chrome's MediaRecorder starts a recording
SAFARI = b"\x00\x00\x00\x20ftypM4A " + b"\x00" * 64


@dataclass
class FakeOpenAI:
    """Answers ``POST /v1/audio/transcriptions`` like OpenAI does; ``reply`` overrides it."""

    status: int = 200
    reply: dict[str, Any] = field(
        default_factory=lambda: {
            "text": "  Remind me to call the dentist tomorrow at nine.  ",
            "languages": [{"code": "en"}],
            "usage": {"type": "duration", "seconds": 30},
        }
    )
    requests: list[httpx2.Request] = field(default_factory=list)
    clients: list[openai.AsyncOpenAI] = field(default_factory=list)

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if self.status != 200:
            return httpx2.Response(self.status, json={"error": {"message": "no"}})
        if not request.url.path.endswith("/audio/transcriptions"):
            return httpx2.Response(404, json={"error": {"message": "no such path"}})
        return httpx2.Response(200, json=self.reply)

    def client_for(self, cfg: VoiceConfig, key: str) -> openai.AsyncOpenAI:
        made = openai.AsyncOpenAI(
            api_key=key,
            base_url=cfg.base_url,
            max_retries=0,
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(self.handler)),
        )
        self.clients.append(made)
        return made


class Rig:
    def __init__(self, store: Store) -> None:
        self.openai = FakeOpenAI()
        self.keys: dict[str, str] = {"openai": fake_key("openai")}
        self.voice = Voice(load_config().voice, self.keys.get, store.engine, self.openai.client_for)
        self.sessions = async_sessionmaker(store.engine)
        app = FastAPI()
        app.state.voice = self.voice
        app.include_router(voice_routes(Depends(lambda: None)))
        self.transport = httpx2.ASGITransport(app=app)
        # As the SDK sends it: a type no web page can send to another site without asking.
        self.http = httpx2.AsyncClient(
            transport=self.transport,
            base_url="http://enzo",
            headers={"content-type": "application/octet-stream"},
        )

    async def rows(self) -> list[VoiceNoteRow]:
        async with self.sessions() as s:
            return list(await s.scalars(select(VoiceNoteRow).order_by(VoiceNoteRow.id)))


@pytest.fixture
async def rig(store: Store) -> AsyncIterator[Rig]:
    made = Rig(store)
    async with made.http:
        yield made


async def test_a_voice_note_becomes_text_and_its_cost_is_recorded(rig: Rig) -> None:
    status = (await rig.http.get("/voice")).json()
    assert status == {
        "available": True,
        "reason": None,
        "account": "OpenAI",
        "model": "gpt-transcribe",
        "per_minute_usd": 0.0045,
    }

    r = await rig.http.post("/voice", content=WEBM, headers={"content-type": "audio/webm"})

    assert r.status_code == 200, r.text
    assert r.json() == {
        "text": "Remind me to call the dentist tomorrow at nine.",
        "seconds": 30.0,
        "cost_usd": 0.00225,  # half a minute at $0.0045 a minute
        "model": "gpt-transcribe",
    }
    [sent] = rig.openai.requests
    assert sent.headers["authorization"] == f"Bearer {fake_key('openai')}"
    assert b'name="model"\r\n\r\ngpt-transcribe\r\n' in sent.content
    assert b'filename="note.webm"' in sent.content  # its kind comes from its bytes
    assert WEBM in sent.content
    assert [c.is_closed() for c in rig.openai.clients] == [True]  # each call closes its client
    [row] = await rig.rows()
    assert (row.outcome, row.model, row.bytes, row.seconds, row.cost_usd, row.error) == (
        "transcribed",
        "gpt-transcribe",
        len(WEBM),
        Decimal(30),
        Decimal("0.00225"),
        None,
    )
    # The words are not kept in the ledger: they go with the message the user sends.
    assert "dentist" not in repr(
        {c.key: getattr(row, c.key) for c in VoiceNoteRow.__table__.columns}
    )


async def test_without_an_api_key_it_says_how_to_connect_one_and_calls_nobody(rig: Rig) -> None:
    rig.keys.clear()  # e.g. only signed in with ChatGPT
    status = (await rig.http.get("/voice")).json()
    assert status["available"] is False
    assert status["reason"] == (
        "Voice notes need an OpenAI API key: connect one with /login openai"
        " (a ChatGPT sign-in is not used for them)."
    )
    r = await rig.http.post("/voice", content=WEBM)
    assert (r.status_code, r.json()["detail"]) == (409, status["reason"])
    assert rig.openai.requests == []
    assert await rig.rows() == []


async def test_a_recording_it_cannot_send_is_refused_before_anything_is_sent(rig: Rig) -> None:
    empty = await rig.http.post("/voice", content=b"")
    unknown = await rig.http.post("/voice", content=b"not a recording at all")
    too_big = await rig.http.post(
        "/voice", content=WEBM, headers={"content-length": str(MAX_BYTES + 1)}
    )
    assert [(r.status_code, r.json()["detail"]) for r in (empty, unknown, too_big)] == [
        (422, "The recording is empty."),
        (415, "Enzo cannot read that kind of recording."),
        (413, "That recording is too long: the most is 25 MB."),
    ]
    assert rig.openai.requests == []


async def test_a_post_another_site_could_send_unasked_is_refused_unsent(rig: Rig) -> None:
    # A web page may send these to any address without the browser asking the gateway first
    # (no preflight), so a page the user visits could spend their OpenAI credit (#102).
    simple = ["text/plain", "application/x-www-form-urlencoded", "multipart/form-data; boundary=x"]
    refused = [
        await rig.http.post("/voice", content=WEBM, headers={"content-type": kind})
        for kind in simple
    ]
    async with httpx2.AsyncClient(transport=rig.transport, base_url="http://enzo") as bare:
        refused.append(await bare.post("/voice", content=WEBM))  # no type at all
    assert {(r.status_code, r.json()["detail"]) for r in refused} == {
        (415, "Send the recording as application/octet-stream or audio/*."),
    }
    assert (rig.openai.requests, await rig.rows()) == ([], [])


async def test_a_recording_streamed_past_the_limit_is_cut_off_unsent(rig: Rig) -> None:
    async def chunks() -> AsyncIterator[bytes]:  # no length declared: counted as it arrives
        yield WEBM
        for _ in range(MAX_BYTES // 2**20):
            yield b"\x00" * 2**20

    r = await rig.http.post("/voice", content=chunks())
    assert (r.status_code, rig.openai.requests) == (413, [])


async def test_what_openai_says_is_told_plainly_and_kept_as_a_failure(rig: Rig) -> None:
    rig.openai.status = 401
    r = await rig.http.post("/voice", content=SAFARI)
    assert (r.status_code, r.json()["detail"]) == (
        502,
        "OpenAI did not accept the key: check it with /check.",
    )
    assert b'filename="note.m4a"' in rig.openai.requests[0].content
    rig.openai.status = 429
    r = await rig.http.post("/voice", content=SAFARI)
    assert r.json()["detail"] == "OpenAI says too many requests, or the account is out of credit."
    rows = await rig.rows()
    assert [(row.outcome, row.cost_usd, row.error) for row in rows] == [
        ("failed", None, "OpenAI did not accept the key: check it with /check."),
        ("failed", None, "OpenAI says too many requests, or the account is out of credit."),
    ]


async def test_a_reply_without_its_length_has_an_unknown_cost_never_zero(rig: Rig) -> None:
    rig.openai.reply = {"text": "Hello", "usage": {"type": "tokens", "input_tokens": 5}}
    r = await rig.http.post("/voice", content=WEBM)
    assert (r.json()["seconds"], r.json()["cost_usd"]) == (None, None)
    [row] = await rig.rows()
    assert (row.seconds, row.cost_usd) == (None, None)


def test_the_kind_of_recording_comes_from_its_bytes() -> None:
    assert [
        audio_type(b)
        for b in (
            WEBM,
            b"OggS\x00\x02",
            SAFARI,
            b"RIFF\x24\x00\x00\x00WAVEfmt ",
            b"fLaC\x00",
            b"ID3\x04\x00",
            b"\xff\xfb\x90\x00",
            b"%PDF-1.7",
            b"",
        )
    ] == ["webm", "ogg", "m4a", "wav", "flac", "mp3", "mp3", None, None]
