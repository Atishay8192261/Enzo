"""A chat as Markdown (EZ-03, ADR 0069): what the person saw, in order, nothing for the model."""

import json
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import markdown_it
import pytest

from enzo.agent import export
from enzo.agent.delivery import FileOut
from enzo.brain import Message, ToolCall
from enzo.brain.fake import ScriptedBrain
from enzo.brain.models import ImagePart, TextPart, ToolResult
from enzo.library import Library
from enzo.memory.guard import hide_secrets, secret_reason
from enzo.store.repository import Store
from enzo.tools.cards import Card, CardItem
from tests.gateway.test_api import client, events, new_conversation
from tests.library.test_library import call, folder, service, tagged

__all__ = ["folder"]  # the fixture, shared with the Library tests

KEY = "sk-" + "0" * 24
CONTEXT = "[sent Mon 7 Dec 2026 09:00; timezone: Europe/London; device: terminal]"
LONDON = ZoneInfo("Europe/London")
AT = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)


def _call(cid: str, name: str, **args: object) -> ToolCall:
    return ToolCall(id=cid, name=name, arguments_json=json.dumps(args))


def _result(cid: str, name: str, content: str = "{}", *, error: str | None = None) -> ToolResult:
    if error:
        return ToolResult(
            call_id=cid, name=name, content=json.dumps({"error": error}), is_error=True
        )
    return ToolResult(call_id=cid, name=name, content=content)


def _labels(c: ToolCall) -> str:
    return {"web_search": "Searched the web for ferries", "delete_file": "Deleting old.md"}.get(
        c.name, c.name
    )


def the_chat() -> str:
    """A chat with text, a step, a picture, a declined approval, a file, a card and a key."""
    history = [
        Message(
            role="user",
            parts=(
                TextPart(text=f"Plan Lisbon. My key is {KEY} oops"),
                ImagePart(id="img_" + "a" * 16, media_type="image/png", width=10, height=10),
                TextPart(text=CONTEXT),
                TextPart(text="[memory] likes window seats"),
            ),
        ),
        Message.assistant(tool_calls=(_call("c1", "web_search", query="secret query words"),)),
        Message.tool(_result("c1", "web_search", "RAW RESULT TEXT")),
        Message.assistant("Here is the plan."),
        Message(role="user", parts=(TextPart(text="Delete old.md"), TextPart(text=CONTEXT))),
        Message.assistant(tool_calls=(_call("c2", "delete_file", path="old.md"),)),
        Message.tool(_result("c2", "delete_file", error="declined")),
        Message.assistant("Okay, I kept it."),
    ]
    plan = FileOut(
        path="Trips/lisbon plan.md",
        name="lisbon plan.md",
        location="~/Enzo/Trips/lisbon plan.md",
        bytes=10,
        media_type="text/markdown",
    )
    card = Card(
        kind="products",
        title="Ferries",
        items=[
            CardItem(
                title="Morning ferry",
                price="€12",
                source="https://ferry.example/a",
                site="ferry.example/a",
                detail="Leaves 08:00",
            )
        ],
    )
    return export.chat_markdown(
        title="Lisbon trip",
        history=history,
        times=[AT] * len(history),
        origins={},
        label=_labels,
        decisions={"c2": export.Decision(approved=False, summary="Delete old.md")},
        files={3: [plan]},
        cards={3: [card]},
        zone=LONDON,
        now=AT,
    )


def test_the_export_holds_what_the_person_saw_in_order() -> None:
    text = the_chat()
    order = [
        "# Lisbon trip",
        "**You** · 7 Dec 2026, 09:00",
        "Plan Lisbon.",
        "_(1 picture attached)_",
        "**Enzo**",
        "- Searched the web for ferries",
        "Here is the plan.",
        "- File: [lisbon plan.md](<../Trips/lisbon%20plan.md>)",
        "**Ferries**",
        "- Morning ferry: €12, [ferry.example/a](<https://ferry.example/a>)",
        "  Leaves 08:00",
        "Delete old.md",
        "- Declined: Delete old.md",
        "Okay, I kept it.",
    ]
    at = [text.index(line) for line in order]
    assert at == sorted(at), text
    assert "Deleting old.md" not in text  # a declined step never ran: no step line


def test_a_link_target_cannot_break_out_of_its_brackets() -> None:
    odd = FileOut(path="a>b <x>.md", name="a>b.md", location="~", bytes=1, media_type="text/plain")
    text = export.chat_markdown(
        title="t",
        history=[Message.user("go"), Message.assistant("ok")],
        times=[],
        origins={},
        label=lambda _c: "",
        decisions={},
        files={1: [odd]},
        cards={},
        zone=LONDON,
        now=AT,
    )
    assert "(<../a%3Eb%20%3Cx%3E.md>)" in text


def test_nothing_for_the_model_and_no_key_leaves_in_it() -> None:
    text = the_chat()
    for never in ("[sent", "timezone:", "[memory]", "window seats", "secret query", "RAW RESULT"):
        assert never not in text, never
    assert KEY not in text
    assert "[redacted]" in text


def test_steps_word_how_they_went_and_session_approvals() -> None:
    history = [
        Message.user("go"),
        Message.assistant(
            tool_calls=(
                _call("a", "web_search"),
                _call("b", "web_search"),
                _call("c", "web_search"),
                _call("d", "web_search"),
            )
        ),
        Message.tool(
            _result("a", "web_search", error="timeout"),
            _result("b", "web_search", error="stopped"),
            _result("c", "web_search", error="not_run"),
            _result("d", "web_search"),
        ),
    ]
    text = export.chat_markdown(
        title="t",
        history=history,
        times=[],
        origins={},
        label=lambda _c: "Searching",
        decisions={
            "d": export.Decision(approved=True, summary="Run pytest", scope="rule"),
        },
        files={},
        cards={},
        zone=LONDON,
        now=AT,
    )
    assert "- Searching · failed\n- Searching · stopped\n- Searching · not run\n" in text
    assert "- Approved for this session: Run pytest\n- Searching\n" in text


def test_runs_enzo_started_are_named_and_handoffs_left_out() -> None:
    history = [
        Message.user("check the oven price"),
        Message.assistant("It is £300."),
        Message.user("REPORTS FOR ENZO"),
        Message.assistant("Done."),
    ]
    text = export.chat_markdown(
        title="t",
        history=history,
        times=[],
        origins={0: "schedule", 2: "handoff"},
        label=lambda _c: "",
        decisions={},
        files={},
        cards={},
        zone=LONDON,
        now=AT,
    )
    assert "**Scheduled run**\n\ncheck the oven price" in text
    assert "REPORTS FOR ENZO" not in text
    assert "**You**" not in text


def test_a_title_with_new_lines_stays_one_heading() -> None:
    text = export.chat_markdown(
        title="a\n# injected",
        history=[Message.user("hi")],
        times=[],
        origins={},
        label=lambda _c: "",
        decisions={},
        files={},
        cards={},
        zone=LONDON,
        now=AT,
    )
    assert text.startswith("# a # injected\n")
    assert export.file_name("Trip / plan\n", AT) == "Trip / plan 2026-12-07.md"


async def test_export_saves_in_exports_keeps_in_the_library_and_downloads(
    store: Store, folder: Path
) -> None:
    sheet = tagged(folder, "budget.csv")
    brain = ScriptedBrain(
        [
            Message(
                role="assistant",
                parts=(
                    call("e_sheet", "create_sheet", path=sheet, columns=["Item"], rows=[["Hotel"]]),
                ),
            ),
            Message.assistant("Your budget is ready."),
        ]
    )
    async with client(service(store, brain, folder)) as c:
        cid = await new_conversation(c)
        words = f"make my budget, key {KEY}"
        r = await c.post(f"/conversations/{cid}/turns", json={"message": words})
        assert events(r.text)[-1][1]["stop"] == "final_answer"

        made = await c.post(f"/conversations/{cid}/export", json={"timezone": "Europe/London"})
        assert made.status_code == 201
        out = made.json()
        assert out["path"].startswith("Exports/make my budget, key ")
        assert out["path"].endswith(".md")
        text = (folder / out["path"]).read_text()
        assert text.index("make my budget") < text.index("Your budget is ready.")
        assert f"- File: [budget.csv](<../{sheet}>)" in text
        assert KEY not in text
        assert "[sent" not in text

        # It opens like any file, and it is in the Library with its chat.
        got = await c.get(f"/files/{out['path']}")
        assert got.status_code == 200
        assert got.text == text
        listed = (await c.get("/library", params={"q": "budget"})).json()["items"]
        [item] = [i for i in listed if i["path"] == out["path"]]
        assert item["conversation_id"] == cid

        # A second export is a second file, never over the first.
        again = (await c.post(f"/conversations/{cid}/export", json={})).json()
        assert again["path"] != out["path"]


async def test_an_empty_or_unknown_chat_is_refused(store: Store, folder: Path) -> None:
    async with client(service(store, ScriptedBrain([]), folder)) as c:
        cid = await new_conversation(c)
        assert (await c.post(f"/conversations/{cid}/export", json={})).status_code == 409
        missing = "00000000-0000-0000-0000-000000000000"
        assert (await c.post(f"/conversations/{missing}/export", json={})).status_code == 404
    assert not (folder / export.FOLDER).exists()


async def test_a_temporary_chats_export_is_not_kept_in_the_library(
    store: Store, folder: Path
) -> None:
    brain = ScriptedBrain([Message.assistant("Sure.")])
    async with client(service(store, brain, folder)) as c:
        cid = await new_conversation(c, kind="main", temporary=True)
        await c.post(f"/conversations/{cid}/turns", json={"message": "a passing thought"})
        out = (await c.post(f"/conversations/{cid}/export", json={})).json()
        assert (folder / out["path"]).is_file()
    paths = {i.path for i in await Library(store.engine, folder).items()}
    assert out["path"] not in paths


def _one(history: list[Message], files: dict[int, list[FileOut]] | None = None) -> str:
    return export.chat_markdown(
        title="t",
        history=history,
        times=[],
        origins={},
        label=lambda _c: "",
        decisions={},
        files=files or {},
        cards={},
        zone=LONDON,
        now=AT,
    )


def test_a_key_in_the_title_never_reaches_the_file_name() -> None:
    name = export.file_name(f"use {KEY} for this", AT)
    assert KEY not in name
    assert name == "use [redacted] for this 2026-12-07.md"


def test_a_long_title_in_any_script_leaves_room_for_a_number() -> None:
    name = export.file_name("日本語" * 30, AT)  # 3 bytes a character
    numbered = name.replace(".md", " (999).md")
    assert len(numbered.encode()) <= 255
    assert name.startswith("日本語")


def test_a_file_link_keeps_hash_question_mark_and_spaces() -> None:
    odd = FileOut(
        path="Budget  #1?.md", name="Budget  #1?.md", location="~", bytes=1, media_type=""
    )
    text = _one([Message.user("go"), Message.assistant("ok")], {1: [odd]})
    assert "(<../Budget%20%20%231%3F.md>)" in text


def test_a_key_is_redacted_before_it_is_quoted_or_encoded() -> None:
    bearer = "abcdefghij" + "1234567890"
    bot = "123456789:" + "A" * 35
    odd = FileOut(path=f"{bot}.md", name=f"{bot}.md", location="~", bytes=1, media_type="")
    history = [Message.user(f"Authorization: Bearer\n{bearer}"), Message.assistant("ok")]
    text = _one(history, {1: [odd]})
    # The token on its own line after "Bearer", and a bot token whose ":" a link would encode.
    for never in (bearer, bot, bot.replace(":", "%3A")):
        assert never not in text, never
    assert "> Authorization: [redacted]" in text
    wrapped = _one([Message.user(f"Authorization:\nBearer\n{bearer}"), Message.assistant("ok")])
    assert bearer not in wrapped
    assert "(<../%5Bredacted%5D.md>)" in text
    # A card's link: its space becomes %20, which would hide "Bearer <token>" from the last pass.
    item = CardItem(title="x", source=f"https://cb.example/?h=Bearer {bearer}", site="cb.example")
    card = Card(kind="products", title="Links", items=[item])
    linked = export.chat_markdown(
        title="t",
        history=[Message.user("go"), Message.assistant("ok")],
        times=[],
        origins={},
        label=lambda _c: "",
        decisions={},
        files={},
        cards={1: [card]},
        zone=LONDON,
        now=AT,
    )
    assert bearer not in linked
    assert "h=[redacted]" in linked


def test_prose_that_wraps_after_bearer_keeps_its_words_and_lines() -> None:
    """Only a header carries a token onto the next line: ordinary prose ending a line with
    "Bearer" keeps the next word and its line break. On one line, a token still goes."""
    prose = "The header type is Bearer\nAuthentication happens at the gateway."
    text = _one([Message.user(prose), Message.assistant("ok")])
    assert "> The header type is Bearer\n> Authentication happens at the gateway." in text
    inline = _one([Message.user("use Bearer abcdefghij1234567890 here"), Message.assistant("ok")])
    assert "> use [redacted] here" in inline


def test_pasted_code_without_its_closing_fence_stays_in_the_users_words() -> None:
    text = _one([Message.user("look:\n```python\nprint(1)"), Message.assistant("**Bold** reply")])
    tokens = markdown_it.MarkdownIt("commonmark").parse(text)
    # The reply is still read as Markdown (a strong run), not swallowed into the code block.
    assert any(t.type == "strong_open" for t in tokens for t in (t.children or [t]))
    fence = next(t for t in tokens if t.type == "fence")
    assert "Bold" not in fence.content


async def test_an_export_never_takes_the_place_of_a_kept_file_that_moved(
    store: Store, folder: Path
) -> None:
    brain = ScriptedBrain([Message.assistant("Sure."), Message.assistant("Sure.")])
    async with client(service(store, brain, folder)) as c:
        first = await new_conversation(c)
        await c.post(f"/conversations/{first}/turns", json={"message": "weekly plan"})
        out = (await c.post(f"/conversations/{first}/export", json={})).json()
        (
            folder / out["path"]
        ).unlink()  # moved out of the Enzo folder by hand: still in the Library
        second = await new_conversation(c)
        await c.post(f"/conversations/{second}/turns", json={"message": "weekly plan"})
        again = (await c.post(f"/conversations/{second}/export", json={})).json()
    assert again["path"] != out["path"]
    assert (folder / again["path"]).stat().st_mode & 0o077 == 0  # only the user can read it


# --- Labelled secrets (ADR 0087) ---------------------------------------------------------------


def _said(words: str) -> str:
    return _one([Message.user(words), Message.assistant(words)])


@pytest.mark.parametrize(
    ("typed", "shown", "secret"),
    [
        ("password: hunter2", "password: [hidden]", "hunter2"),
        ("my PIN = 1234", "my PIN = [hidden]", "1234"),
        ("the otp is 482913", "the otp is [hidden]", "482913"),
        ("my api key is abc123def", "my api key is [hidden]", "abc123def"),
        ("Password - Tr0ub4dor", "Password - [hidden]", "Tr0ub4dor"),
        ("**PIN**: 4821 ok", "**PIN**: [hidden] ok", "4821"),
        ("**password: hunter2**", "**password: [hidden]**", "hunter2"),
        ("use `password = hunter2` here", "use `password = [hidden]` here", "hunter2"),
        ("`otp`: 482913", "`otp`: [hidden]", "482913"),
        ("password: `hunter2`", "password: `[hidden]`", "hunter2"),
    ],
)
def test_a_labelled_secret_is_hidden_and_its_label_kept(
    typed: str, shown: str, secret: str
) -> None:
    text = _said(typed)
    assert secret not in text
    assert text.count(shown) == 2  # the user's words (quoted) and Enzo's reply


def test_a_secret_in_a_code_block_is_hidden() -> None:
    value = "fake" + "0" * 8  # built here, so no scanner reads it as a real password
    reply = f"Here:\n\n```ini\n[db]\nuser = me\npassword = {value}\n```\n"
    text = _one([Message.user("show config"), Message.assistant(reply)])
    assert value not in text
    assert "password = [hidden]" in text
    assert "user = me" in text


def test_the_word_password_without_a_value_is_left_alone() -> None:
    for words in (
        "I changed my password yesterday",
        "Use a password manager, and turn on 2FA.",
        "Reset your PIN at the bank.",
    ):
        assert words in _said(words)


def test_key_shapes_and_card_numbers_are_hidden_too() -> None:
    card = "4242 4242 4242 4242"
    text = _said(f"key {KEY} card {card} id 123-45-6789 at 2026")
    for never in (KEY, card, "123-45-6789"):
        assert never not in text
    assert "at 2026" in text


def test_a_secret_in_a_title_does_not_name_the_file() -> None:
    assert "hunter2" not in export.file_name("password: hunter2", AT)


def test_hide_secrets_covers_every_shape_memory_refuses() -> None:
    token = "a1" * 20  # a long mixed run, no spaces
    for secret in (KEY, token, "123-45-6789", "4242 4242 4242 4242"):
        assert secret_reason(f"x {secret} y")
        assert hide_secrets(f"x {secret} y") == "x [hidden] y"
    # A number that is not a card (fails the Luhn check) stays.
    assert hide_secrets("order 4242 4242 4242 4243") == "order 4242 4242 4242 4243"
