"""Say things to a fresh Enzo with real AI, and see all it did. Nothing here is scripted.

Run from `server/` of the test build:
    uv run python ../monday/say.py "first message" "second" -- "a message in a new chat"
`--` starts a new chat. `restart` as a message closes Enzo and opens it again.
`--private NAME` first puts a file NAME there that only the owner may read. Cards for files, people,
memories, goals and reminders get a yes, as a person would give it; any other card ends the run.
After the last reply it prints what Enzo remembers and each file with who may read it.
"""

import asyncio
import signal
import sys

import chats
from chats import Chat, Enzo, say

chats.OK_TO_RUN |= {
    "remember", "forget", "note_person", "forget_person", "remind", "schedule_task", "edit_code",
    "cancel_scheduled", "remind_birthday", "create_goal", "record_goal_progress", "close_goal",
    "undo_change", "create_web_page", "export_document", "keep_in_library", "write_code_file", "undo_code_change", "track_item", "close_tracked_item",
    "create_sheet",
}  # fmt: skip


async def talk(enzo: Enzo, words: list[str], private: str | None) -> None:
    if private:
        file = enzo.folder / private
        file.write_text("price = 3\ncount = 4\n")
        file.chmod(0o600)
    chat = await enzo.chat()
    for message in words:
        if message == "--":
            chat = await enzo.chat()
        elif message == "restart":
            await enzo.die(signal.SIGTERM)
            await enzo.open()
            chat = Chat(enzo, chat.id)
        else:
            await chat.turn(message)
            await chat.rest()
            for reply in (await chat.replies())[-1:]:
                say(f"ENZO   {reply}")
    kept = (await enzo.http.get("/memory")).raise_for_status().json()["memories"]
    say("REMEMBERS", [m["text"] for m in kept])
    for f in sorted(p for p in enzo.folder.rglob("*") if p.is_file() and ".enzo" not in p.parts):
        say(f"FILE   {f.relative_to(enzo.folder)} mode {f.stat().st_mode & 0o7777:o}, {f.stat().st_size} bytes")
    chats.check(True, "READ IT: this run only says what happened, a person says whether it is right")


if __name__ == "__main__":
    words = sys.argv[1:]
    model, private = "gpt-luna", None
    if "--model" in words:
        i = words.index("--model")
        model = words[i + 1]
        del words[i : i + 2]
    if "--private" in words:
        i = words.index("--private")
        private = words[i + 1]
        del words[i : i + 2]
    chats.CASES.clear()
    chats.CASES["say"] = lambda enzo: talk(enzo, words, private)
    sys.argv[1:] = ["say", "--model", model]
    sys.exit(asyncio.run(chats.main()))
