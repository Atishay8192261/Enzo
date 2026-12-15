"""Recordings to notes (EZ-16, ADR 0078): the card comes before any upload, the pieces come back
as one transcript in order, and action items are saved only as the card lists them. OpenAI is
faked over HTTP with its real request and reply shapes; each piece is answered with its pitch, so
the transcript shows which part of the recording each line came from."""

import asyncio
import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import httpx2
import openai
import pytest

from enzo.agent.temporary import TEMPORARY_NEVER
from enzo.brain.config import VoiceConfig, load_config
from enzo.people.tracked import Tracked
from enzo.recordings import audio
from enzo.recordings import tools as tools_module
from enzo.recordings.tools import (
    ActionItemsParams,
    SavedItems,
    TranscribeParams,
    TranscriptOut,
    recording_tools,
)
from enzo.schedule.store import Schedule
from enzo.store.repository import Store
from enzo.tools.files import FileToolError
from enzo.tools.registry import Prepared, Tool
from enzo.voice import Voice
from tests.fakes import fake_key
from tests.recordings.sounds import THREE, pitch, wav


@dataclass
class FakeOpenAI:
    """``POST /v1/audio/transcriptions``: "tone <pitch>" for each WAV piece; ``fail_at`` (1-based)
    answers that request with a 500."""

    fail_at: int | None = None
    #: This request (1-based) never answers: the turn is stopped while it waits.
    hang_at: int | None = None
    requests: list[bytes] = field(default_factory=list)
    hung: asyncio.Event = field(default_factory=asyncio.Event)

    async def handler(self, request: httpx2.Request) -> httpx2.Response:
        body = await request.aread()
        self.requests.append(body)
        if len(self.requests) == self.hang_at:
            self.hung.set()
            await asyncio.Event().wait()
        if len(self.requests) == self.fail_at:
            return httpx2.Response(500, json={"error": {"message": "down"}})
        start = body.index(b"RIFF")
        size = int.from_bytes(body[start + 4 : start + 8], "little") + 8
        heard = pitch(body[start : start + size])
        return httpx2.Response(
            200,
            json={
                "text": f" tone {heard} ",
                "languages": [{"code": "en"}],
                "usage": {"type": "duration", "seconds": 10},
            },
        )

    def client_for(self, cfg: VoiceConfig, key: str) -> openai.AsyncOpenAI:
        return openai.AsyncOpenAI(
            api_key=key,
            base_url=cfg.base_url,
            max_retries=0,
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(self.handler)),
        )


class Rig:
    def __init__(self, store: Store, tmp_path: Path) -> None:
        self.workspace = tmp_path / "Enzo"
        self.workspace.mkdir()
        self.settings = tmp_path / "config"
        self.settings.mkdir()
        self.openai = FakeOpenAI()
        self.keys: dict[str, str] = {"openai": fake_key("openai")}
        voice = Voice(load_config().voice, self.keys.get, store.engine, self.openai.client_for)
        self.schedule = Schedule(store.engine)
        self.tracked = Tracked(store.engine)
        self.poked = 0
        #: Library paths, casefolded, also of files missing now (``Library.paths``).
        self.kept: set[str] = set()
        made = recording_tools(
            self.workspace,
            voice,
            self.tracked,
            self.schedule,
            private=(self.settings,),
            on_set=self.poke,
            kept=self.library_paths,
        )
        self.transcribe: Tool[TranscribeParams, TranscriptOut] = made[0]
        self.save: Tool[ActionItemsParams, SavedItems] = made[1]

    def poke(self) -> None:
        self.poked += 1

    async def library_paths(self) -> set[str]:
        return self.kept

    async def card(self, path: str, save_as: str | None = None) -> Prepared[TranscribeParams]:
        assert self.transcribe.prepare is not None
        return await self.transcribe.prepare(TranscribeParams(path=path, save_as=save_as))


@pytest.fixture
def rig(store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Rig:
    monkeypatch.setattr(audio, "PIECE_SECONDS", 10)  # three pieces from 29 seconds
    monkeypatch.setattr(audio, "SEARCH_SECONDS", 3)
    return Rig(store, tmp_path)


def recording(rig: Rig, name: str = "standup.wav") -> Path:
    folder = rig.workspace / "Documents"
    folder.mkdir(exist_ok=True)
    return wav(folder / name, THREE)


async def test_a_long_recording_becomes_one_transcript_in_order_after_the_card(rig: Rig) -> None:
    recording(rig)
    card = await rig.card("Documents/standup.wav")
    assert rig.openai.requests == []  # nothing is sent before the yes
    assert rig.transcribe.requires_approval
    assert card.summary == (
        "Turn standup.wav (1 min) into text with your OpenAI account (gpt-transcribe, less than "
        "$0.01). The sound is sent to OpenAI; the transcript is saved as "
        "Documents/Recordings/standup.md."
    )
    assert rig.transcribe.delivers is not None
    asked = TranscribeParams(path="Documents/standup.wav")  # as the brain sent it
    assert rig.transcribe.delivers(asked) == "Documents/Recordings/standup.md"
    assert rig.transcribe.delivers(card.args) == "Documents/Recordings/standup.md"

    done = await rig.transcribe.handler(card.args)
    assert len(rig.openai.requests) == 3
    assert done.complete
    assert done.cost_usd == "0.0022"  # 3 x 10 s at $0.0045 a minute, as OpenAI reported
    saved = (rig.workspace / "Documents/Recordings/standup.md").read_text()
    assert saved.index("tone 300") < saved.index("tone 600") < saved.index("tone 900")
    assert saved.startswith("# standup\n\nTranscript of standup.wav (1 min), made ")
    assert "## 0:00\n\ntone 300" in saved
    assert "It does not say who spoke." in saved
    assert done.transcript.splitlines()[:3] == ["## 0:00", "", "tone 300"]

    with pytest.raises(FileToolError, match="already exists: give save_as another name"):
        await rig.card("Documents/standup.wav")  # a transcript is never replaced
    assert rig.transcribe.prepare is not None
    other = await rig.transcribe.prepare(
        TranscribeParams(path="Documents/standup.wav", save_as="Notes/standup again.md")
    )
    assert "saved as Notes/standup again.md" in (other.summary or "")


async def test_a_call_without_a_card_or_after_the_file_changed_sends_nothing(rig: Rig) -> None:
    path = recording(rig)
    with pytest.raises(FileToolError, match="not shown on a card"):
        await rig.transcribe.handler(TranscribeParams(path=str(path)))
    card = await rig.card("Documents/standup.wav")
    wav(path, ((500, 5.0),))
    with pytest.raises(FileToolError, match="changed after the card"):
        await rig.transcribe.handler(card.args)
    assert rig.openai.requests == []


async def test_a_failed_piece_keeps_what_was_paid_for_and_says_where_it_stops(rig: Rig) -> None:
    recording(rig)
    rig.openai.fail_at = 3
    done = await rig.transcribe.handler((await rig.card("Documents/standup.wav")).args)
    assert not done.complete
    assert done.stopped is not None
    assert done.stopped.startswith("Stopped at 0:19: OpenAI could not turn it into text (500)")
    saved = (rig.workspace / "Documents/Recordings/standup.md").read_text()
    assert "tone 600" in saved
    assert "tone 900" not in saved
    assert saved.rstrip().endswith(done.stopped)


async def test_a_stop_keeps_the_pieces_already_paid_for(rig: Rig) -> None:
    recording(rig)
    rig.openai.hang_at = 3
    card = await rig.card("Documents/standup.wav")

    async def run() -> TranscriptOut:
        return await rig.transcribe.handler(card.args)

    running = asyncio.create_task(run())
    await rig.openai.hung.wait()
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running
    saved = (rig.workspace / "Documents/Recordings/standup.md").read_text()
    assert "tone 300" in saved
    assert "tone 600" in saved
    assert saved.rstrip().endswith("Stopped before the end.")


async def test_a_first_piece_that_fails_saves_nothing(rig: Rig) -> None:
    recording(rig)
    rig.openai.fail_at = 1
    card = await rig.card("Documents/standup.wav")
    with pytest.raises(FileToolError, match=r"could not turn it into text \(500\)"):
        await rig.transcribe.handler(card.args)
    assert not (rig.workspace / "Documents/Recordings").exists()


@pytest.mark.parametrize(
    ("where", "error"),
    [
        ("settings", "Enzo's own settings folder"),
        ("hidden", "internal folder"),
        ("text", "not a recording Enzo reads"),
        ("missing", "no file at"),
        ("not sound", "not a recording Enzo can read"),
    ],
)
async def test_what_is_never_sent(rig: Rig, where: str, error: str) -> None:
    paths = {
        "settings": str(wav(rig.settings / "secret.wav")),
        "hidden": ".enzo/call.wav",
        "text": "Documents/notes.txt",
        "missing": "Documents/gone.mp3",
        "not sound": "Documents/fake.mp3",
    }
    (rig.workspace / ".enzo").mkdir()
    wav(rig.workspace / ".enzo/call.wav")
    (rig.workspace / "Documents").mkdir()
    (rig.workspace / "Documents/notes.txt").write_text("words")
    (rig.workspace / "Documents/fake.mp3").write_text("words, not sound")
    with pytest.raises(FileToolError, match=error):
        await rig.card(paths[where])
    assert rig.openai.requests == []


async def test_a_recording_elsewhere_on_the_computer_is_read_after_the_card(
    rig: Rig, tmp_path: Path
) -> None:
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    wav(downloads / "call.wav")
    card = await rig.card(str(downloads / ".." / "Downloads" / "call.wav"))
    assert card.args.path == str(downloads / "call.wav")  # the real path is what is pinned
    assert card.summary is not None
    assert card.summary.endswith("saved as Documents/Recordings/call.md.")


async def test_without_an_openai_key_it_says_how_to_connect_one(rig: Rig) -> None:
    recording(rig)
    rig.keys.clear()
    with pytest.raises(FileToolError, match="/login openai"):
        await rig.card("Documents/standup.wav")


def items(word: str, today: date) -> ActionItemsParams:
    return ActionItemsParams.model_validate(
        {
            "source": "standup.wav",
            "items": [
                {"what": f"send the {word} deck", "mine": True, "due": str(today + timedelta(3))},
                {"what": f"book the {word} room", "mine": False, "who": "Sam"},
                {"what": f"file the {word} notes", "mine": True, "due": str(today - timedelta(1))},
            ],
        }
    )


async def test_action_items_are_saved_exactly_as_the_card_lists_them(rig: Rig) -> None:
    word = f"zq{uuid.uuid4().hex[:8]}"
    today = date.today()
    asked = items(word, today)
    assert rig.save.requires_approval
    assert rig.save.summary is not None
    soon = today + timedelta(3)
    late = today - timedelta(1)
    assert rig.save.summary(asked).splitlines() == [
        "Save 3 action items from standup.wav:",
        f"- send the {word} deck (you), due {soon:%a %d %b}, reminder at 09:00 that day",
        f"- Sam: book the {word} room",
        f"- file the {word} notes (you), due {late:%a %d %b}",
    ]

    done = await rig.save.handler(asked)
    assert [s.title for s in done.saved] == [
        f"send the {word} deck",
        f"Sam: book the {word} room",
        f"file the {word} notes",
    ]
    assert done.skipped == []
    kinds = {t.title: t.kind for t in await rig.tracked.open() if word in t.title}
    assert kinds == {
        f"send the {word} deck": "other",
        f"Sam: book the {word} room": "waiting_for",
        f"file the {word} notes": "other",
    }
    reminders = [j for j in await rig.schedule.active() if word in j.text]
    assert [j.text for j in reminders] == [f"send the {word} deck (from standup.wav)"]
    assert done.saved[0].reminder is not None
    assert (done.saved[0].reminder.date(), done.saved[0].reminder.hour) == (soon, 9)
    assert rig.poked == 1

    again: Any = await rig.save.handler(asked)  # the same items again: already tracked
    assert again.saved == []
    assert len(again.skipped) == 3


async def test_a_recording_named_by_a_link_is_saved_where_the_card_says(rig: Rig) -> None:
    recording(rig, "Tuesday.wav")
    (rig.workspace / "Documents/latest.wav").symlink_to("Tuesday.wav")
    asked = TranscribeParams(path="Documents/latest.wav")  # as the brain sent it
    card = await rig.card("Documents/latest.wav")
    assert "saved as Documents/Recordings/latest.md" in (card.summary or "")
    assert rig.transcribe.delivers is not None
    assert rig.transcribe.delivers(asked) == "Documents/Recordings/latest.md"
    await rig.transcribe.handler(card.args)
    assert (rig.workspace / "Documents/Recordings/latest.md").is_file()
    assert not (rig.workspace / "Documents/Recordings/Tuesday.md").exists()


async def test_two_recordings_bound_for_one_transcript_send_only_one(rig: Rig) -> None:
    """Calls in one reply run side by side: the second waits for nothing and pays nothing."""
    recording(rig, "standup.wav")
    wav(rig.workspace / "Documents/standup.flac", THREE)
    rig.openai.hang_at = 1
    first = await rig.card("Documents/standup.wav")
    second = await rig.card("Documents/standup.flac")  # the same Documents/Recordings/standup.md

    async def run() -> TranscriptOut:
        return await rig.transcribe.handler(first.args)

    running = asyncio.create_task(run())
    await rig.openai.hung.wait()
    with pytest.raises(FileToolError, match="already being saved as Documents/Recordings/standup"):
        await rig.transcribe.handler(second.args)
    assert len(rig.openai.requests) == 1
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running


async def test_what_is_sent_is_the_recording_the_card_showed(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The recording is copied as it is checked; a change made after the check never reaches
    OpenAI."""
    path = recording(rig)
    card = await rig.card("Documents/standup.wav")
    cut = tools_module._cut

    def swap_then_cut(real: Path, folder: Path) -> list[tuple[float, Path]]:
        wav(path, ((500, 29.0),))  # replaced right after the check
        return cut(real, folder)

    monkeypatch.setattr(tools_module, "_cut", swap_then_cut)
    await rig.transcribe.handler(card.args)
    saved = (rig.workspace / "Documents/Recordings/standup.md").read_text()
    assert "tone 300" in saved
    assert "tone 500" not in saved


def test_a_temporary_chat_never_saves_action_items() -> None:
    assert "save_action_items" in TEMPORARY_NEVER


async def test_two_spellings_of_one_transcript_send_only_one(rig: Rig) -> None:
    """``call.md`` and ``./call.md`` are one file: the second call pays for nothing."""
    recording(rig, "standup.wav")
    wav(rig.workspace / "Documents/standup.flac", THREE)
    rig.openai.hang_at = 1
    first = await rig.card("Documents/standup.wav", "Documents/Recordings/call.md")
    second = await rig.card("Documents/standup.flac", "Documents/Recordings/./call.md")

    async def run() -> TranscriptOut:
        return await rig.transcribe.handler(first.args)

    running = asyncio.create_task(run())
    await rig.openai.hung.wait()
    with pytest.raises(FileToolError, match="already being saved"):
        await rig.transcribe.handler(second.args)
    assert len(rig.openai.requests) == 1
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running


async def test_a_transcript_never_takes_the_place_of_a_kept_file_that_is_missing(
    rig: Rig,
) -> None:
    """That hidden Library entry would come back holding the transcript, also one from a
    temporary chat (ADR 0065)."""
    recording(rig)
    rig.kept = {"documents/recordings/standup.md"}
    with pytest.raises(FileToolError, match="kept in the Library"):
        await rig.card("Documents/standup.wav", "Documents/Recordings/STANDUP.md")
    card = await rig.card("Documents/standup.wav", "Documents/Recordings/standup 2.md")
    rig.kept.add("documents/recordings/standup 2.md")  # kept while the card waited
    with pytest.raises(FileToolError, match="kept in the Library"):
        await rig.transcribe.handler(card.args)
    assert rig.openai.requests == []


async def test_an_action_nobody_took_is_not_waiting_on_someone_else(rig: Rig) -> None:
    word = f"zq{uuid.uuid4().hex[:8]}"
    asked = ActionItemsParams.model_validate(
        {"source": "standup.wav", "items": [{"what": f"book the {word} room", "mine": False}]}
    )
    await rig.save.handler(asked)
    kinds = {t.title: t.kind for t in await rig.tracked.open() if word in t.title}
    assert kinds == {f"book the {word} room": "other"}
