"""The prompt is a pure function of the transcript and the latest summary (ADR 0024)."""

import json
from pathlib import Path

from enzo.agent.service import TurnMeta, _user_message
from enzo.brain.models import ImagePart, Message, NativePart, TextPart, ToolCall, ToolResult
from enzo.compaction import Compaction, Summary, build_view
from enzo.compaction.view import (
    REPORT_CHARS,
    REPORTS_CHARS,
    Retire,
    turn_positions,
    without_replay,
)
from enzo.tools.focus import loaded_toolboxes
from enzo.tools.stored import IDS, OutputStore

SYSTEM = Message.system("rules")
NATIVE = NativePart(provider="anthropic", payload={"thinking": "x"})


def reply(text: str) -> Message:
    return Message(role="assistant", parts=(NATIVE, TextPart(text=text)))


def record(turns: int, made_turn: int, made_offset: int) -> Compaction:
    return Compaction(Summary(turns=turns), turns, made_turn, made_offset, "b", 0, 0)


CALL = ToolCall(id="c1", name="t", arguments_json="{}")
CONVERSATION = [
    Message.user("one"),
    reply("r1"),
    Message.user("two"),
    Message(role="assistant", parts=(NATIVE, CALL)),
    Message.tool(ToolResult(call_id="c1", name="t", content="ok")),
    reply("r2"),
    Message.user("three"),
    reply("r3"),
]


def test_turns_start_at_user_messages() -> None:
    assert turn_positions(CONVERSATION) == [
        (0, 0), (0, 1), (1, 0), (1, 1), (1, 2), (1, 3), (2, 0), (2, 1)
    ]  # fmt: skip
    assert turn_positions([reply("early"), Message.user("u")]) == [(0, 0), (0, 1)]


def test_summarized_turns_go_and_older_replay_data_is_dropped() -> None:
    view = build_view([SYSTEM, *CONVERSATION], record(turns=1, made_turn=2, made_offset=1))
    assert view[0] == SYSTEM
    assert view[1].role == "user"
    assert view[1].text.startswith("[Summary of turns 1 to 1")
    assert [m.text for m in view[2:]] == ["two", "", "", "r2", "three", "r3"]
    # Made in turn 3 after its first message: everything before lost its replay data …
    assert [m.native("anthropic") is not None for m in view[2:]] == [
        False, False, False, False, False, True
    ]  # fmt: skip
    # … and the tool call keeps its pair, word for word.
    assert view[3].tool_calls == (CALL,)
    assert view[4].parts[0] == CONVERSATION[4].parts[0]


def test_no_summary_means_the_conversation_as_it_is() -> None:
    assert build_view([SYSTEM, *CONVERSATION], None) == [SYSTEM, *CONVERSATION]


def test_a_reply_that_was_only_replay_data_is_left_out() -> None:
    assert without_replay(Message(role="assistant", parts=(NATIVE,))) is None
    plain = Message.user("x")
    assert without_replay(plain) is plain


def test_a_long_paste_is_shortened_the_same_way_every_time(tmp_path: Path) -> None:
    store = OutputStore(
        tmp_path, tool_inline_chars=500, paste_inline_chars=1_000, excerpt_chars=100
    )
    shorten = store.shorten_paste
    text = "doc " * 1_000 + "So what does it say about rent?"
    paste = Message(role="user", parts=(TextPart(text=text), TextPart(text="[sent]")))
    first = build_view([SYSTEM, paste], None, paste_limit=1_000, shorten=shorten)
    again = build_view([SYSTEM, paste], None, paste_limit=1_000, shorten=shorten)
    assert first == again  # byte-identical: the cached prefix holds
    words = first[1].parts[0]
    assert isinstance(words, TextPart)
    assert words.text.startswith("doc doc")
    assert "stored text s_" in words.text
    assert "So what does it say about rent?" in words.text  # the question after the document
    assert len(words.text) < 700
    assert first[1].parts[1] == TextPart(text="[sent]")
    short = Message.user("short")
    assert build_view([SYSTEM, short], None, paste_limit=1_000, shorten=shorten)[1] is short


# ---------- old tool results are not repeated (#92) ----------

SCREEN = '- button "Send" [ref=c5]\n' * 200  # a window's elements, ~5K characters
OPENAI = NativePart(provider="openai", payload={"output": [{"type": "reasoning"}]})


def retire_in(tmp_path: Path) -> Retire:
    store = OutputStore(
        tmp_path, tool_inline_chars=50_000, paste_inline_chars=50_000, excerpt_chars=100
    )
    return Retire(
        store, 1_500, observes={"click": "screen", "look": "screen"}, keep=frozenset({"loaded"})
    )


def step(cid: str, name: str, content: str, native: NativePart | None = None) -> list[Message]:
    call = ToolCall(id=cid, name=name, arguments_json="{}")
    asked = Message(role="assistant", parts=(native, call) if native else (call,))
    return [asked, Message.tool(ToolResult(call_id=cid, name=name, content=content))]


def contents(view: list[Message]) -> list[str]:
    return [p.content for m in view for p in m.parts if isinstance(p, ToolResult)]


def test_a_view_a_newer_one_replaced_becomes_a_pointer_to_its_stored_whole(
    tmp_path: Path,
) -> None:
    retire = retire_in(tmp_path)
    chat = [SYSTEM, Message.user("tidy my notes"), *step("c1", "click", SCREEN + "1")]
    chat += step("c2", "click", SCREEN + "2", OPENAI)
    view = build_view(chat, None, retire=retire)
    first, second = contents(view)
    assert first.startswith("[An earlier view, replaced by a newer one below, is not repeated.")
    stored = IDS.findall(first)[0]
    assert retire.store.text(stored) == SCREEN + "1"  # read_stored_output gets it all back
    assert second == SCREEN + "2"  # the newest view stays whole
    assert view == build_view(chat, None, retire=retire)  # the same every time
    assert OPENAI in view[4].parts  # replay data that does not bind its prefix stays


def test_the_turn_in_progress_keeps_its_views_while_claudes_thinking_follows(
    tmp_path: Path,
) -> None:
    """Claude's thinking is checked against everything before it: nothing it saw may change."""
    retire = retire_in(tmp_path)
    chat = [SYSTEM, Message.user("tidy my notes"), *step("c1", "click", SCREEN + "1")]
    chat += step("c2", "click", SCREEN + "2", NATIVE)
    assert contents(build_view(chat, None, retire=retire)) == [SCREEN + "1", SCREEN + "2"]
    # Once the turn is over, the old views go, and so does the thinking that saw them.
    later = build_view([*chat, reply("done"), Message.user("thanks")], None, retire=retire)
    assert all(c.startswith("[") for c in contents(later))
    assert not any(isinstance(p, NativePart) for m in later for p in m.parts)


def test_long_results_of_earlier_turns_go_short_ones_and_kept_tools_stay(tmp_path: Path) -> None:
    retire = retire_in(tmp_path)
    page = (
        '<untrusted-data source="read_page" id="ab">\n'
        + "kettle " * 400
        + '\n</untrusted-data id="ab">'
    )
    chat = [
        SYSTEM,
        Message.user("one"),
        *step("c1", "read_page", page, NATIVE),
        *step("c2", "loaded", "x" * 3_000),
        *step("c3", "remember", "saved"),
        reply("r1"),
        Message.user("two"),
        reply("r2"),
    ]
    view = build_view(chat, None, retire=retire)
    old, loaded, short = contents(view)
    assert old.startswith("[A result from an earlier message is not repeated.")
    found = retire.store.find(IDS.findall(old)[0])
    assert found is not None
    assert found.untrusted  # page text read back later is fenced again
    assert (loaded, short) == ("x" * 3_000, "saved")
    assert view[-1] == reply("r2")  # the turn in progress keeps its thinking
    assert NATIVE in view[2].parts  # thinking from before the page is still valid
    assert view[8] == Message.assistant("r1")  # thinking that saw the page is dropped


def test_a_screenshot_is_not_repeated_once_replaced(tmp_path: Path) -> None:
    retire = retire_in(tmp_path)
    shot = ImagePart(id="img_" + "a" * 16, media_type="image/png", width=800, height=600)
    look = ToolResult(call_id="c1", name="look", content="{}", images=(shot,))
    call = ToolCall(id="c1", name="look", arguments_json="{}")
    chat = [SYSTEM, Message.user("look"), Message.assistant(tool_calls=(call,)), Message.tool(look)]
    chat += step("c2", "click", "small view")
    view = build_view(chat, None, retire=retire)
    assert not any(m.images for m in view)
    assert "view_image shows it again" in contents(view)[0]


# ---------- a task's or watch's chat (ADR 0123) ----------


def a_run(n: int, *, device: str = "schedule", report: str = "") -> list[Message]:
    """One run of "Check the price": the page read, then what it reported."""
    asked = _user_message("Check the price", TurnMeta(device=device, note=f"Run {n}."))
    return [asked, *step(f"c{n}", "read_page", f"page {n}", NATIVE), reply(report or f"${n}.00")]


def load(cid: str, *boxes: str) -> list[Message]:
    call = ToolCall(id=cid, name="load_tools", arguments_json=json.dumps({"toolboxes": boxes}))
    content = json.dumps({"loaded": boxes, "tools": []})
    return [
        Message(role="assistant", parts=(NATIVE, call)),
        Message.tool(ToolResult(call_id=cid, name="load_tools", content=content)),
    ]


def test_a_tasks_older_runs_are_only_what_they_reported() -> None:
    first = a_run(1)
    chat = [SYSTEM, first[0], *load("l1", "files", "google"), *first[1:]]
    for n in range(2, 7):
        chat += a_run(n)
    now = _user_message("Check the price", TurnMeta(device="schedule"))
    view = build_view([*chat, now], None)
    # Runs 5 and 6 whole, 1 to 4 as their reports, in order, in Enzo's own voice.
    assert contents(view)[1:] == ["page 5", "page 6"]
    assert view[1].text.startswith("[Earlier runs in this chat are not repeated (4 of them). What")
    record_ = view[4]
    assert record_.role == "assistant"
    assert [line.split(": ")[-1] for line in record_.text.splitlines()] == [
        "$1.00", "$2.00", "$3.00", "$4.00"
    ]  # fmt: skip
    # What the first run loaded stays loaded: no run pays to load it again.
    assert loaded_toolboxes(view) == ["files", "google"]
    # Every result still follows its call, and no thinking follows what changed.
    calls = [c.id for m in view for c in m.tool_calls]
    results = [p.call_id for m in view for p in m.parts if isinstance(p, ToolResult)]
    assert calls == results
    assert not any(isinstance(p, NativePart) for m in view for p in m.parts)
    assert view[-1] == now


def test_what_the_user_said_in_a_tasks_chat_is_never_reduced() -> None:
    said = _user_message("From now on, say it in euros", TurnMeta(device="web"))
    chat = [SYSTEM, *a_run(1), said, reply("Euros from now on.")]
    for n in range(2, 40):
        chat += a_run(n, device="watch")
    view = build_view([*chat, _user_message("And now?", TurnMeta(device="web"))], None)
    assert said in view
    assert view[view.index(said) + 1].text == "Euros from now on."
    # An ordinary chat is sent as it is, however long.
    plain = [SYSTEM]
    for n in range(40):
        plain += [_user_message(f"q{n}", TurnMeta(device="web")), reply("a")]
    assert build_view(plain, None) == plain


def test_a_tasks_chat_stops_growing() -> None:
    chat = [SYSTEM]
    sizes = []
    for n in range(1, 301):
        chat += a_run(n, report=f"Run {n}: " + "it fell again, by a little more. " * 40)
        view = build_view(
            [*chat, _user_message("Check the price", TurnMeta(device="schedule"))], None
        )
        sizes.append(sum(len(m.model_dump_json()) for m in view))
    assert max(sizes[100:]) < 1.05 * sizes[100]
    (record_,) = [m for m in view if m.text.startswith("- ")]
    lines = record_.text.splitlines()
    assert len(record_.text) <= REPORTS_CHARS + len(lines)
    assert "Run 298: " in lines[-1]  # the newest are the ones that stay
    assert all(len(line) < REPORT_CHARS + 40 for line in lines)


def test_a_run_that_never_answered_leaves_no_line() -> None:
    silent = _user_message("Check the price", TurnMeta(device="schedule"))
    chat = [SYSTEM, silent, silent, silent, silent]
    view = build_view(chat, None)
    assert view[1].text == "[Earlier runs in this chat are not repeated (1 of them).]"
    assert not [m for m in view if m.role == "assistant"]
