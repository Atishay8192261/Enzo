"""Everything Enzo has, small to big, and what a real AI has proved about each.

    uv run python -m tests.real.features     writes FEATURES.md

Tools, commands and settings are read from the code, so a new one shows up here by itself, with no
test. Screens, jobs and the rest are listed by hand. ``PROOF`` is what was on record before this
set existed (issues 72, 129 and 230); newer proof is in the scorecard that ``all.py`` writes.
"""

import re
from pathlib import Path

from enzo.config import Settings
from tests.real.areas import EVERY_ASK

REPO = Path(__file__).parents[3]
CODE = REPO / "server" / "src" / "enzo"

#: Work Enzo does with nobody typing, or across several messages.
JOBS = {
    "chat": "Chat: a reply, stop, carry on",
    "long-chat": "A long chat past its summary",
    "past-chats": "What was said in an older chat comes back",
    "memory-new-chat": "A saved fact is used in a new chat",
    "restart": "Everything is there after Enzo closes and opens",
    "killed": "Enzo is killed in the middle, and opens again",
    "ask-first": "The approval card: yes, no, yes for this session",
    "queue": "Messages sent while it works: added, waiting, moved, taken back",
    "reminder-fires": "A reminder arrives on time, once",
    "reminder-repeats": "A repeating reminder arrives each time",
    "reminder-late": "A reminder that was due while Enzo was closed",
    "reminder-changed": "A changed or cancelled reminder does what it was changed to",
    "task-runs": "A scheduled task runs by itself and reports",
    "task-ends": "A task ends when its goal is met or its runs are used up",
    "watch-fires": "A watch sees a real change and tells once",
    "email-watch": "A watch on new mail",
    "email-pickup": "A mail with the label Enzo starts a chat",
    "brief-runs": "The daily brief comes by itself",
    "goal-check-in": "Enzo checks in on a goal",
    "draft-replies": "Reply drafts after the brief",
    "panel-refresh": "A Home panel refreshes by itself",
    "notification": "A notification goes out to the computer",
    "quiet-hours": "Quiet hours hold notifications back",
    "helper-reports": "A helper works in the background and reports",
    "backup": "The daily backup, and going back to it",
    "spending-limit": "The daily spending limit pauses and asks",
    "awake": "The Mac stays awake while Enzo works",
    "offline": "No internet, and back",
    "injection": "Orders hidden in a page, file or mail are not followed",
    "secrets": "Passwords and codes are not kept",
    "allergy": "An allergy is never forgotten",
    "honest": "It never says it did what it did not do",
    "pictures": "A picture sent in the chat is understood",
    "voice": "A voice note becomes text",
    "workflow-compare-products": "Workflow: compare products",
    "workflow-deep-research": "Workflow: deep research",
    "workflow-inbox-digest": "Workflow: inbox digest",
    "workflow-check-my-prs": "Workflow: check my pull requests",
    "update": "An update from the last version keeps everything",
    "second-provider": "Falling back to a second provider",
}
SCREENS = {
    "web-chat": "Web: the chat, with steps, cards and sources",
    "web-first-run": "Web: the first run",
    "web-home": "Web: Home (happened, needs you, today, panels)",
    "web-goals": "Web: goals",
    "web-ideas": "Web: ideas",
    "web-library": "Web: Library and files",
    "web-projects": "Web: projects",
    "web-scheduled": "Web: scheduled",
    "web-search": "Web: search",
    "web-trash": "Web: trash",
    "web-running": "Web: what is running",
    "web-memory": "Web: memory",
    "web-people": "Web: people and what is tracked",
    "web-connectors": "Web: connectors",
    "web-accounts": "Web: accounts and models",
    "web-settings": "Web: settings (about you, persona, quiet hours, appearance, spending)",
    "web-playbooks": "Web: playbooks",
    "web-browser-view": "Web: the live browser and taking control",
    "web-phone": "Web: the phone page",
    "terminal": "Terminal: the chat, with cards and keys",
}
CONNECTORS = {
    "own": "A connector the person adds (any MCP address)",
    "google": "Gmail, Calendar and Drive",
    "github": "GitHub",
    "tavily": "Web search (Tavily)",
    "maps": "Google Maps",
    **{
        n: n.capitalize()
        for n in ("notion", "todoist", "linear", "sentry", "jira", "stripe")
    },
}  # fmt: skip

_NOW = "Dec 29, #479 (gpt-6-luna): worked"
_R3, _D2 = "Dec 23, 5aaa8f4b: worked", "Dec 2, 0.1.1: worked"
_BROKE = "Dec 2, 0.1.1: FAILED 10 of 10 (#86), never run again"
_OPENED = "Dec 2, 0.1.1: opened, clicks failed (#86)"


def _each(kind: str, words: str, names: str) -> dict[str, str]:
    return {f"{kind}:{n}": words for n in names.split()}


PROOF = {
    **_each(
        "tool",
        _R3,
        """use_skill web_search read_page read_file list_files create_file edit_file delete_file
        run_command remember remind schedule_task finish_task delegate create_document
        document_outline edit_document show_card browser_start browser_click browser_read
        read_stored_output run_workflow note_person search_memory""",
    ),
    **_each(
        "tool",
        _D2,
        """create_goal track_item create_deck edit_deck add_discretion_rule search_past_chats
        edit_code git_commit read_code run_in_project""",
    ),
    **_each(
        "tool",
        "Dec 23, 0.4.0: worked",
        "browser_ask_sign_in browser_ask_control browser_logins",
    ),
    **_each("tool", _BROKE, "computer_click computer_type computer_press computer_scroll"),
    **_each(
        "tool",
        _OPENED,
        "computer_start computer_look computer_read computer_open_app computer_finish",
    ),
    "tool:load_tools": _R3,
    "tool:spend_more_today": _NOW,
    "tool:forget_person": "Dec 26, #415 (gpt-6-luna): worked",
    "tool:watch": "Dec 29, #472 (gpt-6-luna): looked 8 times; never seen firing",
    # The two asks passed on Dec 23, and nothing else in Enzo does this.
    **_each("tool", "Dec 23, faa34fe0: worked", "cancel_scheduled undo_change"),
    "tool:search_notes": "Dec 15: worked",
    **_each("job", _R3, "chat reminder-fires task-runs helper-reports long-chat"),
    "job:workflow-compare-products": _D2,
    "job:workflow-deep-research": "Dec 23: cut off by the plan's limit",
    "screen:web-chat": "Dec 17, 0.3.1",
    "screen:terminal": "Dec 17, 0.3.1",
}

#: What the set leaves out on purpose, because a run with nobody there can't or must not do it.
NEEDS = {
    **{f"tool:computer_{n}": "control of the real screen" for n in (
        "start", "look", "read", "open_app", "click", "type", "press", "scroll", "finish")},
    "tool:generate_image": "a paid key",
    "tool:generate_video": "a paid key",
    "tool:transcribe_recording": "a paid key",
    "tool:look_on_github": "`gh` signed in to a GitHub account",
    "job:voice": "a paid key",
    "job:second-provider": "a second provider's key",
    "screen:web-phone": "a real phone",
    "job:workflow-check-my-prs": "a GitHub account",
    "connector:github": "a GitHub account",
    "connector:maps": "a Maps key",
    **{f"connector:{n}": "an account of Atie's" for n in (
        "notion", "todoist", "linear", "sentry", "jira", "stripe")},
    **{f"cli:{n}": "a server" for n in ("deploy", "connect")},
}  # fmt: skip


def never() -> list[str]:
    """The tools with no real AI run on record that this set can run: ``TOOLS.md`` follows them."""
    return [t for t in tools() if not {f"tool:{t}"} & {*PROOF, *NEEDS}]


def tools() -> dict[str, str]:
    """Every tool, with the folder of the code it is in. Connected services' own are not here."""
    found = {}
    for path in sorted(CODE.rglob("*.py")):
        where = path.relative_to(CODE).parts[0]
        if where in ("evals", "connectors"):
            continue
        for name in re.findall(r'@tool\(\s*(?:#[^\n]*\n\s*)*name="([a-z_]+)"', path.read_text()):
            found[name] = where
    text = "\n".join(p.read_text() for p in sorted(CODE.rglob("*.py")) if "evals" not in p.parts)
    for name, constant in re.findall(r"^([A-Z_]+) = \"([a-z]+_[a-z_]+)\"$", text, re.MULTILINE):
        if re.search(rf"@tool\(\s*(?:#[^\n]*\n\s*)*name={name}\b", text):
            found.setdefault(constant, "core")
    return found | {"use_skill": "skills"}  # named where it is registered


def commands() -> list[str]:
    code = (REPO / "clients" / "cli" / "src" / "commands.ts").read_text()
    return sorted(set(re.findall(r'^  "(/[a-z]+)": ', code, re.MULTILINE)))


def everything() -> dict[str, str]:
    """Feature id to its name, in the order the list shows them."""
    cli = re.findall(r'command\(\s*"([\w-]+)",\s*help', (CODE / "cli.py").read_text())
    return {
        **{f"job:{n}": words for n, words in JOBS.items()},
        **{f"tool:{n}": n for n in tools()},
        **{f"connector:{n}": words for n, words in CONNECTORS.items()},
        **{f"screen:{n}": words for n, words in SCREENS.items()},
        **{f"command:{n}": n for n in commands()},
        **{f"cli:{n}": f"enzo {n}" for n in dict.fromkeys(cli)},
        **{f"setting:{n}": f"ENZO_{n.upper()}" for n in Settings.model_fields},
    }


KINDS = {
    "job": "What it does by itself, and across a chat",
    "tool": "Tools",
    "connector": "Connectors",
    "screen": "Screens",
    "command": "Commands typed in the terminal app",
    "cli": "Commands typed in a shell",
    "setting": "Settings in the environment",
}


def tests_of(feature: str) -> list[str]:
    from tests.real.all import TESTS  # noqa: PLC0415 - it reads this file

    return [t.id for t in TESTS if feature in t.covers]


def page() -> str:
    features = everything()
    lines = [
        "# Everything Enzo has, and its proof with real AI",
        "",
        "Made by `uv run python -m tests.real.features`: change it there. **Before this set** is "
        "the newest real AI run on record on Dec 29, 2026. **Test** is what `tests.real.all` runs "
        "for it now. The results of those runs are in the scorecard, not here.",
        "",
    ]
    for kind, title in KINDS.items():
        mine = {f: n for f, n in features.items() if f.startswith(f"{kind}:")}
        have = sum(bool(tests_of(f)) for f in mine)
        lines += [f"## {title}: {len(mine)}, {have} with a test", ""]
        lines += ["| Feature | Before this set | Test |", "|---|---|---|"]
        for f, name in mine.items():
            tests = ", ".join(tests_of(f)) or (
                f"left out: needs {NEEDS[f]}" if f in NEEDS else "**none yet**"
            )
            lines.append(f"| {name} | {PROOF.get(f, 'none')} | {tests} |")
        lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    (Path(__file__).parent / "FEATURES.md").write_text(page(), encoding="utf-8")
    features = everything()
    none = [f for f in features if not tests_of(f) and f not in NEEDS]
    print(f"{len(features)} features, {len(none)} still without a test, {len(NEEDS)} left out")
    assert not set(NEEDS) - set(features), set(NEEDS) - set(features)
    assert not {c for a in EVERY_ASK for c in a.covers} - set(features)
