"""Every typed command of the terminal app, and every screen of the web app, after a real AI made
something to show there. Nothing here is scripted.

Run from `server/`: uv run python ../monday/tour.py terminal|web [--model gpt-luna]
A person first tells Enzo a few things. Then each command is typed in a real terminal, or each
screen is opened in a real Chrome, and must show those things.
"""

import asyncio
import os
import re
import sys

import chats
from chats import OK_TO_RUN, Enzo, Terminal, Web, check, say

OK_TO_RUN |= {
    "remember", "note_person", "remind", "schedule_task", "create_goal", "keep_idea", "track_item",
    "add_discretion_rule", "create_document", "create_sheet", "keep_in_library", "watch",
    "enable_watch",
}  # fmt: skip
TOLD = (
    "remember that i hate cilantro",
    "my goal is to run a 5k by may",
    "remind me every day at 9 to stretch",
    "idea: learn to make pasta by hand someday",
    "my neighbor ruth is a vet",
    "lent my drill to omar",
    "never mention my surgery to anyone outside this chat",
    "make a word doc called tram plan: tram 28 leaves every 12 minutes",
)

#: What is typed, and what must then be on the screen (a pattern, any case).
TYPED = (
    ("/memory", "cilantro"),
    ("/help", "/[a-z]+ "),
    ("/memory sensitive", "health|sensitive"),
    ("/goals", "5k"),
    ("/goals done", "goal|done|none"),
    ("/scheduled", "stretch"),
    ("/reminders", "stretch"),
    ("/tasks", "stretch"),
    ("/watches", "watch"),
    ("/hooks", "watch"),
    ("/ideas", "pasta"),
    ("/idea 1", "start|dismiss"),
    ("/people", "ruth"),
    ("/tracked", "drill"),
    ("/privacy", "surgery"),
    ("/library", "tram"),
    ("/libitem 1", "open|save"),
    ("/libsave 1", "saved|copy|enzo/"),
    ("/libremove 1", "trash"),
    ("/usage", "token|cost|plan|today"),
    ("/context", "full|summar|token"),
    ("/models", "fast|balanced|powerful"),
    ("/connections", "connected|openai"),
    ("/connectors", "connect"),
    ("/check openai", "openai"),
    ("/approvals", "approved|nothing"),
    ("/about", "about"),
    ("/persona", "friend|aide"),
    ("/persona plain", "plain"),
    ("/playbooks", "playbook"),
    ("/projects", "folder|project"),
    ("/quiet 22:00-07:30", "22:00"),
    ("/quiet", "22:00"),
    ("/logins", "login|vault"),
    ("/phone", "phone"),
    ("/media", "limit|image|spen"),
    ("/brief", "brief|today"),
    ("/helpers", "helper|nothing"),
    ("/running", "running|nothing"),
    ("/workflows", "compare"),
    ("/runs", "run|workflow"),
    ("/run check-my-prs octo/pizza", "github"),  # not connected here: it says so
    ("/runsteps 1", "run|step"),
    ("/stoprun 1", "run"),
    ("/stophelper 1", "helper"),
    ("/keep", "already kept"),
    ("/feed", "happened|feed|nothing|new"),
    ("/details on", "details on"),
    ("/details off", "details off"),
    ("/retry", "nothing to send"),
    ("/copy", "cop"),
    ("/rename spring plans", "spring plans"),
    ("/pin", ""),
    ("/export", "export|saved|enzo/"),
    ("/trash", "trash"),
    ("/update", "newest|version|up to date|couldn't check"),  # a test Enzo never asks
    ("/chats", "cilantro|spring"),
    ("/chats cilantro", r"that match[\s\S]*spring plans"),
    ("/resume", "spring|cilantro"),
    ("/model", "auto|luna|sol"),
    ("/login", "chatgpt|key"),
    ("/logout", "openai|tavily|disconnect"),
    ("/forget", "cilantro"),
    ("/cancel", "stretch"),
    ("/enable", "watch|nothing"),
    ("/delete", "trash|delete"),
    ("/ideadrop 1", "dismissed"),
    ("/main", ""),
    ("/fork", ""),
    ("/sidebar", ""),
    ("/temp", "temporary|won't remember"),
    ("/new", ""),
)


class Screen:
    """What a terminal shows: its last words are drawn piece by piece, all over the place."""

    def __init__(self, rows: int = 40, columns: int = 110) -> None:
        self.cells = [[" "] * columns for _ in range(rows)]
        self.row = self.column = 0

    def feed(self, data: str) -> None:
        for m in re.finditer(r"\x1b\[([\d;]*)([A-Za-z])|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|"
                             r"\x1b\[[?>=<][\d;$]*[A-Za-z]|\x1b[^\[\]]|([^\x1b])", data):  # fmt: skip
            numbers, move, letter = m[1], m[2], m[3]
            if move in ("H", "f"):
                at = [int(n or 1) for n in (numbers or "1;1").split(";")]
                self.row, self.column = at[0] - 1, (at[1] if len(at) > 1 else 1) - 1
            elif move == "C":
                self.column += int(numbers or 1)
            elif move == "J" and numbers in ("2", "3"):
                self.cells = [[" "] * len(r) for r in self.cells]
            elif letter == "\r":
                self.column = 0
            elif letter == "\n":
                self.row += 1
            elif letter:
                if 0 <= self.row < len(self.cells) and 0 <= self.column < len(self.cells[0]):
                    self.cells[self.row][self.column] = letter
                self.column += 1

    def text(self) -> str:
        return "\n".join("".join(r).rstrip() for r in self.cells)

    def answer(self, typed: str) -> str:
        """The newest card for this command; without one, all that is there but the command."""
        head = " ".join(typed.split()[:2])
        text = self.text()
        for name in (f"╭─ {typed} ", f"╭─ {head} ", f"╭─ {typed.split()[0]} "):
            if name in text:
                return text.rpartition(name)[2]
        return text.replace(typed, "")


async def told(enzo: Enzo) -> chats.Chat:
    """The person tells Enzo a few things, each in a message, and it keeps them."""
    chat = await enzo.chat()
    for words in TOLD:
        await chat.turn(words)
        await chat.rest()
    return chat


async def case_terminal(enzo: Enzo) -> None:
    chat = await told(enzo)
    app = Terminal(chat)
    await app.open()
    screen, read = Screen(), 0
    try:
        for typed, want in TYPED:
            before = screen.text()
            await app.keys(typed)
            await asyncio.sleep(0.3)
            await app.keys("\r")
            shown = ""
            for _ in range(40):
                await asyncio.sleep(0.25)
                screen.feed(app.seen[read:].decode("utf-8", "replace"))
                read = len(app.seen)
                shown = screen.answer(typed)
                if screen.text() != before and re.search(want, shown, re.IGNORECASE):
                    break
            good = re.search(want, shown, re.IGNORECASE) is not None
            good = good and "Unknown command" not in shown and app.process.poll() is None
            check(good, f"{typed} shows {want or 'no error'} [command:{typed.split()[0]}]")
            if not good:
                say(f"SCREEN after {typed}:\n{shown}")
            await app.keys("\x1b")
            await asyncio.sleep(0.2)
        await app.keys("/quit", "\r")
        await asyncio.to_thread(app.process.wait, 15)
        ended = app.process.returncode
        check(ended == 0, f"/quit ends the app: {ended} [command:/quit]")
    finally:
        if app.process.poll() is None:
            await app.close()


#: Settings, section by section, and what each must show.
SECTIONS = {
    "Accounts": ("web-accounts", "model|ChatGPT|account"),
    "Connections": ("web-connectors", "connect"),
    "Phone": ("web-phone", "phone"),
    "About you": ("web-settings", "about"),
    "Memories": ("web-memory", "cilantro"),
    "Quiet hours": ("web-settings", "quiet"),
    "Spending": ("web-settings", "limit|day"),
    "Images and videos": ("web-settings", "image"),
    "Scheduled tasks": ("web-scheduled", "stretch"),
    "Code projects": ("web-projects", "folder|project"),
    "Playbooks": ("web-playbooks", "playbook"),
    "Appearance": ("web-settings", "light|dark"),
    "About Enzo": ("web-settings", "version|enzo"),
}


async def case_web(enzo: Enzo) -> None:
    chat = await told(enzo)
    # This person finished the setup long ago: its window would cover every place.
    (await enzo.http.post("/setup/done")).raise_for_status()
    app = Web(chat)
    await app.open()
    page = app.page
    problems: list[str] = []
    page.on("pageerror", lambda e: problems.append(str(e)))

    async def shows(where: str, want: str, screen: str) -> None:
        text = ""
        for _ in range(40):
            text = await page.locator("body").inner_text()
            if re.search(want, text, re.IGNORECASE):
                return check(True, f"{where} shows {want} [screen:{screen}]")
            await asyncio.sleep(0.25)
        check(False, f"{where} shows {want} [screen:{screen}]; it says: "
              f"{' '.join(text.split())[:300]}")

    try:
        await shows("the chat", "tram", "web-chat")
        # Home, Ideas, Goals, People, Library...: whatever places this version has.
        places = page.get_by_role("navigation", name="Places").get_by_role("button")
        names = [n.strip() for n in await places.all_inner_texts() if n.strip()]
        say(f"PLACES {names}")
        check(bool(names), "the places are there")
        wants = {"home": "pasta|stretch|5k|today", "goals": "5k", "ideas": "pasta",
                 "people": "ruth", "library": "tram"}  # fmt: skip
        for n in range(await places.count()):
            name = (await places.nth(n).inner_text()).strip()
            await places.nth(n).click()
            key = next((k for k in wants if k in name.lower()), None)
            await shows(f"the place {name or n}", wants[key] if key else r"\w",
                        f"web-{key}" if key else "web-chat")
        await page.get_by_role("button", name="Search", exact=True).first.click()
        await page.keyboard.type("cilantro")
        await shows("search", "cilantro", "web-search")
        await page.keyboard.press("Escape")
        await page.get_by_role("button", name=re.compile("^Settings")).first.click()
        for name, (screen, want) in SECTIONS.items():
            await page.get_by_role("button", name=name, exact=True).first.click()
            await shows(f"Settings, {name}", want, screen)
            back = page.get_by_role("button", name="Back to Settings")
            if await back.count() and await back.first.is_visible():
                await back.first.click()
        check(not problems, f"no error in the page: {problems[:3]}")
    finally:
        await app.close()


CASES = {"terminal": case_terminal, "web": case_web}

if __name__ == "__main__":
    if told_by_test := os.environ.get("TOUR_TOLD"):  # only to try this script with no AI
        TOLD = tuple(told_by_test.split("\n"))
    chats.CASES.clear()
    chats.CASES.update(CASES)
    sys.exit(asyncio.run(chats.main()))
