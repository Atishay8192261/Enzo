"""Run a shell command in the user's Enzo folder (spec §7.2.2 Core; ADR 0039).

Every command waits for the user's yes to its exact text and the folder it runs in (§12.3): a
command can do anything the user can, so there is no list of "safe" ones. Then it runs:

- in the Enzo folder or a folder inside it (never Enzo's hidden one), with no input;
- with only plain settings from the gateway's environment (``PATH``, ``HOME``, language): never
  Enzo's own settings, keys or tokens, so a command cannot read a secret it was not given; git may
  ask the user's own ``gh`` for its GitHub sign-in (``enzo.tools.gh_git``);
- under a keeper of its own (``enzo.boxes.keeper``, ADR 0039 #5), which stops everything it started
  when it ends, runs too long, the user stops the turn, or Enzo itself dies;
- with its output capped, and fenced as outside data (§12.4): a command's output that says
  "ignore your instructions" is only text.

Files a command makes or changes in the Enzo folder go with the reply (§10.3, ADR 0038 #5): the
folder is read before and after, and the result starts with what changed (``made``).
"""

import asyncio
import contextlib
import hashlib
import json
import operator
import os
import re
import shlex
import sys
import time
from collections import OrderedDict
from collections.abc import AsyncIterator, Coroutine, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from textwrap import shorten
from typing import Any, ClassVar, Protocol

from pydantic import BaseModel, ConfigDict, Field
from pydantic.json_schema import SkipJsonSchema

from enzo.boxes import github, keeper, needs
from enzo.boxes.kept import kept
from enzo.boxes.limits import took_too_much
from enzo.boxes.manager import Boxes, Space, can_box, settle, shuts_off_this_computer
from enzo.boxes.reach import (
    MAC,
    hidden_names,
    named_paths,
    never_opened,
    reach_of,
    refusal,
)
from enzo.context import conversation_var
from enzo.paths import shown
from enzo.tools.boundaries import FACE_REFUSAL, installs_or_runs_face_library
from enzo.tools.files import FileToolError, Workspace
from enzo.tools.gh_git import refuse_bare_clone, refuse_setup, settings, token
from enzo.tools.registry import AlwaysAsks, Outgoing, Prepared, SessionRule, Tool, plain_words, tool
from enzo.tools.risky import risk

#: Settings a command may see from the gateway's environment; everything else stays out.
PASSED_ENV = (
    "PATH",
    "HOME",
    "USER",
    "LOGNAME",
    "SHELL",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "TZ",
    "TMPDIR",
)
#: The most output kept (stdout and stderr together, as the user would see them in a terminal).
MAX_OUTPUT_CHARS = 200_000
MAX_COMMAND_CHARS = 4_000
DEFAULT_COMMAND_TIMEOUT_S = 60
MAX_COMMAND_TIMEOUT_S = 600
#: The most files read in the Enzo folder before and after a command; past it, none are reported.
MAX_SCANNED = 20_000
#: More changed files than this is a batch (an unzip, a build), not a file to hand over.
MAX_MADE = 10
#: Folders whose files are a program's cache, never something the user asked for.
_CACHES = frozenset({"__pycache__", "node_modules"})

#: What a command says it needs beyond its box, the same for the Enzo folder and for projects.
INTERNET: Any = Field(
    default=False,
    exclude_if=operator.not_,  # the card's exact details show only what the command asks for
    description="True when the command needs the internet (a download, an install, git fetch).",
)
THIS_COMPUTER: Any = Field(
    default=False,
    exclude_if=operator.not_,
    description=(
        "True when the command must reach a program on this computer: a local database, or a "
        "server that it starts and calls."
    ),
)
HIDDEN: Any = Field(
    default=[],
    exclude_if=operator.not_,
    max_length=5,
    description=(
        "Hidden files or folders outside the folder that the command must read, in full "
        "(~/.claude/settings.json). They are closed otherwise, because programs keep keys there. "
        "Read only."
    ),
)
OUTSIDE_SANDBOX: Any = Field(
    default=False,
    exclude_if=operator.not_,
    description=(
        "Commands run in a sandbox: they reach the folder they run in, installed tools, and paths "
        "outside it that the command itself names in full (~/Downloads/a.pdf). The last way out, "
        "for what no path or internet access helps with (Docker, Homebrew, opening an app, an "
        "SSH key). Refused until the same command has failed in the sandbox in this chat."
    ),
)
WHY_OUTSIDE: Any = Field(
    default=None,
    exclude_if=operator.not_,
    max_length=200,
    description="With outside_sandbox: what the sandbox kept from it, in a few words for the user.",
)

type Stamps = dict[str, tuple[int, int]]


class ShellParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    command: str = Field(
        min_length=1,
        max_length=MAX_COMMAND_CHARS,
        description="The exact shell command (sh syntax), as the user would type it.",
    )
    folder: str = Field(
        default=".",
        max_length=500,
        description="Folder inside the Enzo folder to run it in; . is the top.",
    )
    timeout_s: int = Field(
        default=DEFAULT_COMMAND_TIMEOUT_S,
        ge=1,
        le=MAX_COMMAND_TIMEOUT_S,
        description="Stop the command after this many seconds.",
    )
    internet: bool = INTERNET
    this_computer: bool = THIS_COMPUTER
    hidden: list[str] = HIDDEN
    outside_sandbox: bool = OUTSIDE_SANDBOX
    why_outside: str | None = WHY_OUTSIDE
    #: The files the command names, as they were when the user was asked (path: SHA-256),
    #: pinned before the call asks or runs, never from the brain (security review M1).
    files: SkipJsonSchema[dict[str, str] | None] = None
    #: Where the paths it names led when the user was asked: the box opens them, so a link
    #: changed since then stops the command. Never from the brain.
    opens: SkipJsonSchema[list[str] | None] = None
    #: The card said that it is signed in to GitHub. Never from the brain.
    github: SkipJsonSchema[bool] = False


class CommandResult(BaseModel):
    #: Files the command made or changed in the Enzo folder: they go with the reply. First, and
    #: kept whole when the rest is shortened, so it is read from Enzo's own words, never from
    #: what the command printed.
    made: list[str] | None = Field(default=None, exclude_if=lambda v: v is None)
    WHOLE_FIELDS: ClassVar[tuple[str, ...]] = ("made",)
    command: str
    #: Where it ran, as the user would type it: ~/Enzo/project.
    ran_in: str
    #: None when it was stopped before it finished (timed out).
    exit_code: int | None
    #: What it printed (stdout and stderr together), cut to the last part when too long.
    output: str
    truncated: bool
    timed_out: bool
    #: What the box kept from the command, when it failed for that: Enzo's own words.
    refused: str | None = Field(default=None, exclude_if=lambda v: v is None)
    #: Why Enzo stopped it before its time was up (too much memory, a disk nearly full).
    stopped: str | None = Field(default=None, exclude_if=lambda v: v is None)
    took_ms: float


def shell_tools(
    root: Path, *, private: Sequence[Path] = (), boxes: Boxes | None = None
) -> list[Tool[Any, Any]]:
    """``run_command``, confined to the Enzo folder at ``root``. A command that names one of
    ``private`` (Enzo's own settings, where the user's playbooks are) is refused before anyone is
    asked (ADR 0050)."""
    workspace = Workspace(root)
    boxes = boxes or Boxes(private=private)

    async def check(params: ShellParams) -> Prepared[ShellParams]:
        """Pins the files the command names (``sh build.sh``) to their contents now, so the yes
        covers the script as it was when the user was asked (security review M1)."""
        refuse_private(params.command, private)
        refuse_setup(params.command)
        try:
            folder = workspace.resolve(params.folder, folder_ok=True)
        except FileToolError:
            return Prepared(params.model_copy(update={"files": {}, "opens": []}))
        refuse_bare_clone(params.command, folder)
        pins = await asyncio.to_thread(file_pins, params.command, folder)
        last_way_out(params)
        refuse_hidden(params, folder, root, private)
        params = params.model_copy(update=await needed(params, folder, root))
        opens = opened(params, folder)
        return Prepared(
            params.model_copy(update={"files": pins, "opens": opens}),
            summary=card_words(_where(params.folder), params, folder, root, private),
        )

    def same_command(params: ShellParams) -> SessionRule | AlwaysAsks | None:
        """The exact same command in the same folder (ADR 0049)."""
        try:
            folder = workspace.resolve(params.folder, folder_ok=True)
        except FileToolError:
            return None
        return command_rule(params, folder)

    @tool(
        name="run_command",
        description=(
            "Run a shell command in the user's Enzo folder (or a folder inside it) and return "
            "what it printed and its exit code. For tasks that need a program: converting "
            "files, counting, checking a project, git (clone, commit, push). Not for reading or "
            "writing files (use the file tools) or for the web (use the web tools). A file the "
            "command makes goes with your reply only if the command names it (python chart.py "
            "chart.png). Temporary files go in $TMPDIR."
        ),
        requires_approval=True,
        reports_made=True,
        ended=how_it_ended,
        line=boxes.line.place,
        # The command's own limit is what stops it; this only backs it up.
        timeout_s=MAX_COMMAND_TIMEOUT_S + 30,
        untrusted_output=True,
        local_output=True,
        summary=lambda p: f"Run this in {_where(p.folder)}: {p.command}",
        activity=_activity,
        outbound=_outbound,
        session=same_command,
        prepare=check,
    )
    async def run_command(params: ShellParams) -> CommandResult:
        refuse_private(params.command, private)
        folder = workspace.resolve(params.folder, folder_ok=True)
        if not folder.is_dir():
            msg = f"{params.folder} is not a folder in the Enzo folder"
            raise FileToolError(msg)
        if params.files is not None:
            await asyncio.to_thread(check_pins, params.files)
        check_opens(params.opens, params, folder)
        top = workspace.resolve(".", folder_ok=True)
        before = await asyncio.to_thread(stamps, top)
        result = await run(
            params.command,
            folder,
            params.timeout_s,
            await space_for(params, boxes, folder, top, own_words=True),
        )
        changed = made(before, await asyncio.to_thread(stamps, top), params.command)
        return result.model_copy(update={"made": changed or None})

    return [run_command]


def call_run_command(command: str) -> str:
    """The exact calls that run ``command``, for a refusal elsewhere: told only "use run_command",
    real AI answered that Enzo can't do it (ADR 0132 #4)."""
    return (
        'call load_tools with toolboxes ["files"], then call run_command, which shows the user a '
        f"card to approve it. The command: {command}"
    )


def stamps(root: Path) -> Stamps | None:
    """Each file in the Enzo folder, by its path inside it: (modified time, size). Hidden files
    and folders and caches are left out (Enzo never hands those over). None when the folder
    holds more than ``MAX_SCANNED`` files: then nothing is reported."""
    found: Stamps = {}
    folders = [root]
    while folders:
        try:
            entries = list(os.scandir(folders.pop()))
        except OSError:
            continue
        for entry in entries:
            if entry.name.startswith(".") or entry.name in _CACHES:
                continue
            try:
                if entry.is_dir(follow_symlinks=False):
                    folders.append(Path(entry.path))
                    continue
                if not entry.is_file(follow_symlinks=False):
                    continue
                stat = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            path = Path(entry.path).relative_to(root).as_posix()
            try:
                path.encode()
            except UnicodeEncodeError:  # not UTF-8 on disk: it could never be sent with a reply
                continue
            found[path] = (stat.st_mtime_ns, stat.st_size)
            if len(found) > MAX_SCANNED:
                return None
    return found


def made(before: Stamps | None, after: Stamps | None, command: str) -> list[str]:
    """The files new or changed between two readings that ``command`` names, when at most
    ``MAX_MADE`` changed in all. Anything else changed meanwhile (a note the user saved, a file Enzo
    wrote for another chat) is not the command's own."""
    if before is None or after is None:
        return []
    changed = [path for path, stamp in after.items() if before.get(path) != stamp]
    if len(changed) > MAX_MADE:  # a batch (an unzip), even if the command names one of it
        return []
    return sorted(path for path in changed if names(path, command))


def names(path: str, command: str) -> bool:
    """Whether ``command`` names the file at ``path`` (inside the Enzo folder): that path or the
    file's own name, standing on its own (``n.csv`` is not named by ``n.csv.bak``)."""
    unescaped = re.sub(r"\\(.)", r"\1", command)  # sales\ report.csv names "sales report.csv"
    return any(
        re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w-]|\.\w)", text)
        for name in {path, path.rsplit("/", 1)[-1]}
        for text in (command, unescaped)
    )


#: The start of a ``CommandResult`` that names files: right after the fence, as Enzo wrote it.
_MADE = re.compile(r'\A(?:<untrusted-data [^>\n]*>\n)?\{"made":')


def made_in(content: str) -> list[str]:
    """The files a stored ``run_command`` result says it made. Only its very start is read,
    which Enzo wrote before anything the command printed."""
    start = _MADE.match(content)
    if start is None:
        return []
    try:
        value, _ = json.JSONDecoder().raw_decode(content, start.end())
    except ValueError:
        return []
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


#: Ways a command names Enzo's own settings folder without its full path.
_SETTINGS = re.compile(r"\.config/+enzo\b|xdg_config_home", re.IGNORECASE)


def refuse_private(command: str, private: Sequence[Path]) -> None:
    """Refuse a command that names Enzo's own settings folder (the user's playbooks, accounts):
    by its path, as ``~/.config/enzo``, ``$HOME/.config/enzo``, or through ``XDG_CONFIG_HOME``.
    Its text is all Enzo can check; the user still sees every command first."""
    if installs_or_runs_face_library(command):  # a hard boundary: no approval lifts it (ADR 0105)
        raise FileToolError(FACE_REFUSAL)
    if not private:
        return
    text = command.casefold()
    named = [str(p.expanduser()).casefold() for p in private]
    named += [shown(p.expanduser()).casefold() for p in private]
    if _SETTINGS.search(command) or any(n in text for n in named):
        msg = (
            "Enzo does not run commands that reach its own settings folder (the user's "
            "playbooks and accounts). The user edits playbooks with /playbooks."
        )
        raise FileToolError(msg)


class Asked(Protocol):
    """What the Enzo folder's command and a project's have in common."""

    command: str
    internet: bool
    this_computer: bool
    hidden: list[str]
    outside_sandbox: bool
    why_outside: str | None
    github: bool


def command_rule(asked: Asked, folder: Path) -> SessionRule | AlwaysAsks:
    """What approving a command for the session covers: that exact text in that folder, never a
    command that deletes, sends, pushes, merges or publishes, that reads hidden files, or that runs
    outside the sandbox (it asks every time, ADR 0049)."""
    text = asked.command.strip()
    if asked.outside_sandbox:
        return AlwaysAsks("runs outside the sandbox")
    if asked.hidden:
        return AlwaysAsks("reads hidden files")
    if why := risk(text):
        return AlwaysAsks(why)
    first = shorten(text, 60, placeholder=" …")  # the card has just shown all of it
    pins = "".join(f"\n{p}:{_digest(p)}" for p in _named_files(text, folder))
    network = _network(asked)
    return SessionRule(
        key=f"command\n{folder}\n{text}{pins}" + (f"\n{network}" if network else ""),
        words=f"{first} in {shown(folder)}{network.replace(_SENDS, '')}",
    )


def opened(asked: Asked, folder: Path) -> list[str]:
    """Where each path that the command names leads now, and whether it can be boxed."""
    paths = [*named_paths(asked.command, folder), *_hidden_paths(asked)]
    return [str(p) for p in paths] + ([] if can_box() else ["no sandbox"])


def check_opens(opens: list[str] | None, asked: Asked, folder: Path) -> None:
    if opens is not None and opens != opened(asked, folder):
        msg = (
            "a path in the command leads somewhere else than when the user was asked, so the "
            "command was not run. Ask again if it should run."
        )
        raise FileToolError(msg)


async def needed(asked: Asked, folder: Path, top: Path) -> dict[str, bool]:
    """What the command plainly needs beyond what was asked for, so the first card says it. Refuses,
    before the user is asked, one that no sandbox can run."""
    if asked.outside_sandbox or not can_box():
        return {"github": False}
    if program := needs.never_boxed(asked.command):
        _may_leave(asked.command)
        msg = f"{program} does not work in the sandbox. Ask again with outside_sandbox: true."
        raise FileToolError(msg)
    if await signs_in(asked, folder, top):
        return {"github": True, "internet": False}
    return {
        "github": False,
        "internet": asked.internet or needs.internet(asked.command),
        "this_computer": asked.this_computer or needs.this_computer(asked.command),
    }


async def signs_in(asked: Asked, folder: Path, top: Path) -> bool:
    """Whether ``asked`` gets the sign-in of the user's ``gh`` in its box. Refuses, before the user
    is asked, one that needs it and cannot get it."""
    if asked.outside_sandbox or not can_box() or not github.named(asked.command):
        return False
    try:
        only = github.plain(asked.command, folder, top)
    except github.ElsewhereError:
        return False
    except github.NotPlainError:
        if not github.needs(asked.command) or await token(_env()) is None:
            return False
        _may_leave(asked.command)
        raise
    return only is not None and await token(_env()) is not None


async def space_for(
    asked: Asked, boxes: Boxes, folder: Path, top: Path, *, own_words: bool = False
) -> Space:
    if asked.github and not asked.outside_sandbox:  # looked at again: the yes may be hours old
        only, sign_in = github.plain(asked.command, folder, top), await token(_env())
        if only is not None and sign_in is not None:
            own_words = own_words and only.top.samefile(top)
            return Space(boxes, only.top, internet=True, own_words=own_words, github=sign_in)
    return Space(
        boxes,
        top,
        internet=asked.internet,
        this_computer=asked.this_computer,
        hidden=tuple(_hidden_paths(asked)),
        outside_sandbox=asked.outside_sandbox,
        own_words=own_words,
    )


def _hidden_paths(asked: Asked) -> list[Path]:
    return [Path(h).expanduser().resolve() for h in asked.hidden]


def refuse_hidden(asked: Asked, folder: Path, top: Path, private: Sequence[Path]) -> None:
    """Refuses a command that names a hidden file it could not read, before the user is asked."""
    if asked.outside_sandbox or not can_box():
        return
    said, never = _hidden_paths(asked), never_opened(private)
    named = hidden_names(asked.command, folder, top=top)
    if keys := [p for p in (*named, *said) if any(p.is_relative_to(n) for n in never)]:
        _may_leave(asked.command)
        msg = f"{shown(keys[0])} is where keys are. Only a command outside the sandbox can use it."
        raise FileToolError(msg)
    if closed := [p for p in named if not any(p.is_relative_to(h) for h in said)]:
        msg = (
            f"{shown(closed[0])} is hidden, so it is closed: programs keep settings and keys in "
            "hidden files. If the task needs to read it, ask again with it in `hidden`."
        )
        raise FileToolError(msg)


def how_it_ended(result: CommandResult) -> str | None:
    """For the step's own line in the chat: a command that was stopped must not look done."""
    if result.stopped:
        return f"stopped: {result.stopped}"
    return "the sandbox stopped part of it" if result.refused else None


def card_words(
    where: str, asked: Asked, folder: Path, top: Path, private: Sequence[Path] = ()
) -> str:
    """The approval card for one command: where it runs, what it may reach beyond that, and then the
    exact text, last, so that nothing in it can pass for Enzo's words."""
    if asked.outside_sandbox:
        why = f"\nWhy: {plain_words(asked.why_outside, 200)}" if asked.why_outside else ""
        return f"Run this in {where}, outside the sandbox ({_ALL}): {asked.command}{why}"
    if not can_box():
        return f"Run this in {where} (no sandbox here: {_ALL}): {asked.command}"
    more = _network(asked)
    if asked.github and (only := github.plain(asked.command, folder, top)):
        # What it names is all in one folder (``enzo.boxes.allowed``); a path in a text is a text.
        more += "" if only.top == top.resolve() else f", opening {_listed([only.top])}"
        return f"Run this in {where}{more}: {asked.command}"
    reach = reach_of(asked.command, folder, top=top, private=private, hidden=_hidden_paths(asked))
    if reach.named:
        more += f", opening {_listed(reach.named)}"
    if reach.hidden:
        more += f", reading {_listed(reach.hidden)} (hidden files can hold passwords or keys)"
    return f"Run this in {where}{more}: {asked.command}"


_ALL = "it can reach your whole computer"
_SENDS = " (it could send files out)"


def _listed(paths: Sequence[Path]) -> str:
    return ", ".join(plain_words(shown(p), 1_000) for p in paths)


def _network(asked: Asked) -> str:
    """What a command may connect to, as the system can really keep it."""
    if asked.github:
        return ", signed in to GitHub as you"
    local = asked.this_computer or (asked.internet and not shuts_off_this_computer())
    if not (asked.internet or (asked.this_computer and not MAC)):
        return ", with access to programs on this computer" if local else ""
    also = " and programs on this computer" if local else ""
    return f", with internet{_SENDS}{also}"


#: Commands that failed in the sandbox though neither a path nor the internet would help, per
#: chat: only those may ask to run outside it.
MAX_FAILED = 1_000
_failed: OrderedDict[tuple[str | None, str], None] = OrderedDict()


def _may_leave(command: str) -> None:
    _failed[(conversation_var.get(), command)] = None
    if len(_failed) > MAX_FAILED:
        _failed.popitem(last=False)


def last_way_out(asked: Asked) -> None:
    """Refuses a command that asks to run outside the sandbox before it failed inside it."""
    if (
        asked.outside_sandbox
        and can_box()
        and (conversation_var.get(), asked.command) not in _failed
    ):
        msg = (
            "Run this in the sandbox first (outside_sandbox: false), with the path it needs "
            "in the command, internet: true or this_computer: true. Ask to run it outside only "
            "if it still fails."
        )
        raise FileToolError(msg)


#: At most this many named files are pinned: a command naming more is still the same text.
MAX_PINNED = 50


def file_pins(command: str, folder: Path) -> dict[str, str]:
    """The files ``command`` names in ``folder``, each with its SHA-256 now."""
    return {str(path): _digest(path) for path in _named_files(command.strip(), folder)}


def check_pins(pins: dict[str, str]) -> None:
    """Refuses to run when a file the command names changed since the user was asked: the yes
    was for the script as it was then (security review M1)."""
    for name, digest in pins.items():
        path = Path(name)
        if _digest(path) != digest:
            msg = (
                f"{shown(path)} changed after the user was asked, so the command was not run. "
                "Ask again if it should run with the file as it is now."
            )
            raise FileToolError(msg)


def _named_files(text: str, folder: Path) -> list[Path]:
    """The files inside ``folder`` that ``text`` names (``sh build.sh``, ``python tool.py``,
    ``--config=ci.toml``). Approving a command for the session covers those files as they are
    now: once Enzo (or anything) edits one, the same text asks again."""
    try:
        words = shlex.split(text, comments=True)
    except ValueError:  # an unclosed quote: the plain words still name files
        words = text.split()
    base = folder.resolve()
    found: list[Path] = []
    for word in words:
        name = word.partition("=")[2] if word.startswith("-") else word
        if not name or len(found) >= MAX_PINNED:
            continue
        with contextlib.suppress(OSError, ValueError):
            path = (folder / name).expanduser().resolve()
            if path.is_file() and path.is_relative_to(base) and path not in found:
                found.append(path)
    return found


def _digest(path: Path) -> str:
    try:
        with path.open("rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()
    except OSError:
        return "unreadable"


class _ProcessProtocol(asyncio.subprocess.SubprocessStreamProtocol):
    """Stream protocol that signals ``exited`` as soon as the process exits, before pipe EOF."""

    def __init__(
        self, exited: asyncio.Event, *, limit: int, loop: asyncio.AbstractEventLoop
    ) -> None:
        super().__init__(limit=limit, loop=loop)
        self._exited = exited

    def process_exited(self) -> None:
        super().process_exited()
        self._exited.set()


#: How long the keeper may take to stop everything, a little over its own limit.
_KEEPER_STOP_S = keeper.STOP_S + 2


async def run(command: str, folder: Path, timeout_s: float, space: Space) -> CommandResult:
    """Run ``command`` with ``sh -c`` in ``folder``, in a box that opens ``space.top`` and what the
    command names, under a keeper that stops all it started on timeout, on cancellation, and when
    Enzo dies (ADR 0118)."""
    async with _apart(space), kept(space.top, own_words=space.own_words) as put_back:
        if space.github:  # what is on disk may have changed since it was looked at
            await asyncio.to_thread(github.plain, command, folder, space.top)
        result = await _run(command, folder, timeout_s, space)
    if put_back.undone:
        undone = ", ".join(put_back.undone)
        words = f"Enzo put back what a command may not change: {undone}."
        result.refused = f"{result.refused} {words}" if result.refused else words
    return result


#: Which folders commands work in now, and whether one is signed in to GitHub there.
_working: list[tuple[Path, bool]] = []
#: How long a command waits for one it may not run beside.
APART_S = 20.0


@asynccontextmanager
async def _apart(space: Space) -> AsyncIterator[None]:
    """A command that is signed in to GitHub never runs beside another in the same folder: that one
    could change a repository's settings under it, after they were checked."""
    mine = (space.top.resolve(), space.github is not None)

    def beside() -> bool:
        return any(
            (signed or mine[1]) and (top.is_relative_to(mine[0]) or mine[0].is_relative_to(top))
            for top, signed in _working
        )

    until = time.monotonic() + APART_S
    while beside():
        if time.monotonic() > until:
            msg = "Not run: another command still works in this folder. Try again when it is done."
            raise FileToolError(msg)
        await asyncio.sleep(0.05)
    _working.append(mine)
    try:
        yield
    finally:
        _working.remove(mine)


async def _run(command: str, folder: Path, timeout_s: float, space: Space) -> CommandResult:
    boxes = space.boxes
    network = {"internet": space.internet, "this_computer": space.this_computer}
    boxed = not space.outside_sandbox and can_box()
    names = "" if space.github else command  # signed in, it opens no other folder than its own
    reach = (
        reach_of(names, folder, top=space.top, private=boxes.private, hidden=space.hidden)
        if boxed
        else None
    )
    env = _env() if boxed else _env() | await settings(command, _env())
    sign_in = space.github if boxed else None
    if sign_in and not github.inside(folder, space.top):
        folder = space.top  # it goes there first, and could not see where it started
    job = await asyncio.to_thread(
        boxes.make, command, folder, env, reach, **network, sign_in=sign_in
    )
    started = time.perf_counter()
    loop = asyncio.get_running_loop()
    exited = asyncio.Event()
    transport, protocol = await loop.subprocess_exec(
        lambda: _ProcessProtocol(exited, limit=65536, loop=loop),
        sys.executable,
        "-I",
        "-S",
        keeper.__file__,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        env={},
        start_new_session=True,
    )
    proc = asyncio.subprocess.Process(transport, protocol, loop)
    assert proc.stdin is not None and proc.stdout is not None  # noqa: S101, PT018 - both piped
    output, lifeline = proc.stdout, proc.stdin
    lifeline.write(json.dumps(job).encode() + b"\n")
    chunks = bytearray()

    async def read() -> None:
        while block := await output.read(65536):
            chunks.extend(block)
            if len(chunks) > MAX_OUTPUT_CHARS * 4:  # keep memory bounded; the end is kept
                del chunks[: len(chunks) - MAX_OUTPUT_CHARS * 4]

    reader = asyncio.create_task(read())
    try:
        too_much = took_too_much(proc.pid, job["mark"], space.top)
        timed_out, stopped = await _over(exited, too_much, timeout_s)
    finally:  # also when the turn was stopped: nothing it started keeps running
        lifeline.close()
        await asyncio.shield(_ended(transport, proc, exited, reader, Path(job["own"])))
    code = proc.returncode
    if code is not None and code < 0:  # the keeper was killed: said as a shell says it
        code = 128 - code
    text = chunks.decode("utf-8", errors="replace")
    if sign_in:
        text = text.replace(sign_in[1], "[hidden]")
    kept_from = None
    if reach and code:
        kept_from = github.refusal(text) if sign_in else None
        kept_from = kept_from or refusal(text, reach, **network)
    if reach and code and not (kept_from and kept_from.narrower):
        _may_leave(command)
    truncated = len(text) > MAX_OUTPUT_CHARS
    if truncated:
        text = text[-MAX_OUTPUT_CHARS:]
    return CommandResult(
        command=command,
        ran_in=shown(folder),
        exit_code=None if timed_out or stopped else code,
        output=text,
        truncated=truncated,
        timed_out=timed_out,
        refused=kept_from.words if kept_from else None,
        stopped=stopped,
        took_ms=round((time.perf_counter() - started) * 1000, 1),
    )


async def _over(
    exited: asyncio.Event, too_much: Coroutine[Any, Any, str], timeout_s: float
) -> tuple[bool, str | None]:
    """Waits until the command ended, or has to: whether its time ran out, or why else."""
    watching = asyncio.create_task(too_much)
    # Not proc.wait(): CPython's waits for the end of the output too, which a program that left
    # the group could hold open (macOS).
    done = asyncio.create_task(exited.wait())
    try:
        await asyncio.wait({done, watching}, timeout=timeout_s, return_when=asyncio.FIRST_COMPLETED)
        if done.done():
            return False, None
        return (False, watching.result()) if watching.done() else (True, None)
    finally:
        watching.cancel()
        done.cancel()


async def _ended(
    transport: asyncio.SubprocessTransport,
    proc: asyncio.subprocess.Process,
    exited: asyncio.Event,
    reader: asyncio.Task[None],
    own: Path,
) -> None:
    """Waits for the keeper to stop everything, then for the rest of the output. A keeper that was
    killed, or that cannot finish, leaves its folder behind, and the stopping to Enzo."""
    try:
        async with asyncio.timeout(_KEEPER_STOP_S):
            await exited.wait()
    except TimeoutError:
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        await exited.wait()
    await asyncio.to_thread(settle, own, now=True)
    if not (await asyncio.wait({reader}, timeout=1))[0]:
        reader.cancel()
    transport.close()  # a program still alive may hold the output: Enzo lets go of its own end


def _env() -> dict[str, str]:
    env = {k: v for k in PASSED_ENV if (v := os.environ.get(k)) is not None}
    env["TERM"] = "dumb"
    env["NO_COLOR"] = "1"
    return env


def _where(folder: str) -> str:
    return "your Enzo folder" if folder in {"", "."} else f"{folder} in your Enzo folder"


def _activity(params: ShellParams) -> str:
    first = params.command.strip().splitlines()[0] if params.command.strip() else ""
    return f"Running a command: {first[:80]}"


def _outbound(params: ShellParams) -> list[Outgoing]:
    """A command can send what it holds anywhere (curl, mail): checked like a message."""
    return [Outgoing(text=params.command, channel="message")]
