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
import os
import re
import secrets
import shlex
import signal
import sys
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict, Field
from pydantic.json_schema import SkipJsonSchema

from enzo.boxes import keeper
from enzo.paths import shown
from enzo.tools.boundaries import FACE_REFUSAL, installs_or_runs_face_library
from enzo.tools.files import FileToolError, Workspace
from enzo.tools.gh_git import refuse_bare_clone, refuse_setup, settings
from enzo.tools.registry import AlwaysAsks, Outgoing, Prepared, SessionRule, Tool, tool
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
#: In the environment of everything a command starts: finds it on Linux if its keeper was killed.
RUN_MARK = "ENZO_RUN"
MAX_COMMAND_CHARS = 4_000
DEFAULT_COMMAND_TIMEOUT_S = 60
MAX_COMMAND_TIMEOUT_S = 600
#: The most files read in the Enzo folder before and after a command; past it, none are reported.
MAX_SCANNED = 20_000
#: More changed files than this is a batch (an unzip, a build), not a file to hand over.
MAX_MADE = 10
#: Folders whose files are a program's cache, never something the user asked for.
_CACHES = frozenset({"__pycache__", "node_modules"})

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
    #: The files the command names, as they were when the user was asked (path: SHA-256),
    #: pinned before the call asks or runs, never from the brain (security review M1).
    files: SkipJsonSchema[dict[str, str] | None] = None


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
    took_ms: float


def shell_tools(root: Path, *, private: Sequence[Path] = ()) -> list[Tool[Any, Any]]:
    """``run_command``, confined to the Enzo folder at ``root``. A command that names one of
    ``private`` (Enzo's own settings, where the user's playbooks are) is refused before anyone is
    asked (ADR 0050)."""
    workspace = Workspace(root)

    async def check(params: ShellParams) -> Prepared[ShellParams]:
        """Pins the files the command names (``sh build.sh``) to their contents now, so the yes
        covers the script as it was when the user was asked (security review M1)."""
        refuse_private(params.command, private)
        refuse_setup(params.command)
        try:
            folder = workspace.resolve(params.folder, folder_ok=True)
        except FileToolError:
            return Prepared(params.model_copy(update={"files": {}}))
        refuse_bare_clone(params.command, folder)
        pins = await asyncio.to_thread(file_pins, params.command, folder)
        return Prepared(params.model_copy(update={"files": pins}))

    def same_command(params: ShellParams) -> SessionRule | AlwaysAsks | None:
        """The exact same command in the same folder (ADR 0049)."""
        try:
            folder = workspace.resolve(params.folder, folder_ok=True)
        except FileToolError:
            return None
        return command_rule(params.command, folder)

    @tool(
        name="run_command",
        description=(
            "Run a shell command in the user's Enzo folder (or a folder inside it) and return "
            "what it printed and its exit code. For tasks that need a program: converting "
            "files, counting, checking a project, git (clone, commit, push). Not for reading or "
            "writing files (use the file tools) or for the web (use the web tools). A file the "
            "command makes goes with your reply only if the command names it (python chart.py "
            "chart.png)."
        ),
        requires_approval=True,
        reports_made=True,
        # The command's own limit is what stops it; this only backs it up.
        timeout_s=MAX_COMMAND_TIMEOUT_S + 30,
        untrusted_output=True,
        local_output=True,
        summary=_summary,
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
        top = workspace.resolve(".", folder_ok=True)
        before = await asyncio.to_thread(stamps, top)
        result = await run_as_user(params.command, folder, params.timeout_s)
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


def command_rule(command: str, folder: Path) -> SessionRule | AlwaysAsks:
    """What approving ``command`` for the session covers: that exact text in that folder, never a
    command that deletes, sends, pushes, merges or publishes (it asks every time, ADR 0049)."""
    text = command.strip()
    if why := risk(text):
        return AlwaysAsks(why)
    first = text.splitlines()[0][:120] if text else ""
    pins = "".join(f"\n{p}:{_digest(p)}" for p in _named_files(text, folder))
    return SessionRule(key=f"command\n{folder}\n{text}{pins}", words=f"{first} in {shown(folder)}")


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


async def run_as_user(command: str, folder: Path, timeout_s: float) -> CommandResult:
    """:func:`run`, with git signed in to GitHub as the user's own ``gh`` is (ADR 0132 #8)."""
    return await run(command, folder, timeout_s, await settings(command, _env()))


async def run(
    command: str, folder: Path, timeout_s: float, extra: Mapping[str, str] | None = None
) -> CommandResult:
    """Run ``command`` with ``sh -c`` in ``folder``, under a keeper that stops all it started on
    timeout, on cancellation, and when Enzo dies. ``extra``: settings on top of the plain ones."""
    started = time.perf_counter()
    loop = asyncio.get_running_loop()
    exited = asyncio.Event()
    told, tell = os.pipe()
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
        pass_fds=(tell,),
    )
    os.close(tell)
    proc = asyncio.subprocess.Process(transport, protocol, loop)
    assert proc.stdin is not None and proc.stdout is not None  # noqa: S101, PT018 - both piped
    output, lifeline = proc.stdout, proc.stdin
    mark = secrets.token_hex(8)
    env = _env() | dict(extra or {}) | {RUN_MARK: mark}
    job = {"command": command, "folder": str(folder), "env": env, "tell": tell}
    lifeline.write(json.dumps(job).encode() + b"\n")
    chunks = bytearray()
    timed_out = False

    async def read() -> None:
        while block := await output.read(65536):
            chunks.extend(block)
            if len(chunks) > MAX_OUTPUT_CHARS * 4:  # keep memory bounded; the end is kept
                del chunks[: len(chunks) - MAX_OUTPUT_CHARS * 4]

    reader = asyncio.create_task(read())
    try:
        async with asyncio.timeout(timeout_s):
            # Not proc.wait(): CPython's waits for the end of the output too, which a program
            # that left the group could hold open (macOS).
            await exited.wait()
    except TimeoutError:
        timed_out = True
    finally:  # also when the turn was stopped: nothing it started keeps running
        lifeline.close()
        await asyncio.shield(_ended(transport, proc, exited, reader, told, mark))
    code = proc.returncode
    if code is not None and code < 0:  # the keeper was killed: said as a shell says it
        code = 128 - code
    text = chunks.decode("utf-8", errors="replace")
    truncated = len(text) > MAX_OUTPUT_CHARS
    if truncated:
        text = text[-MAX_OUTPUT_CHARS:]
    return CommandResult(
        command=command,
        ran_in=shown(folder),
        exit_code=None if timed_out else code,
        output=text,
        truncated=truncated,
        timed_out=timed_out,
        took_ms=round((time.perf_counter() - started) * 1000, 1),
    )


async def _ended(
    transport: asyncio.SubprocessTransport,
    proc: asyncio.subprocess.Process,
    exited: asyncio.Event,
    reader: asyncio.Task[None],
    told: int,
    mark: str,
) -> None:
    """Waits for the keeper to stop everything, then for the rest of the output. A keeper that was
    killed (a command can do that), or that cannot finish, leaves the stopping to Enzo."""
    try:
        async with asyncio.timeout(_KEEPER_STOP_S):
            await exited.wait()
    except TimeoutError:
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        await exited.wait()
    with os.fdopen(told, "rb") as pipe:
        first = pipe.read()  # both ends are closed by now: it never waits
    if proc.returncode is None or proc.returncode < 0:
        if first:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(int(first), signal.SIGKILL)
        for pid in await asyncio.to_thread(strays, mark):
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(pid, signal.SIGKILL)
    if not (await asyncio.wait({reader}, timeout=1))[0]:
        reader.cancel()
    transport.close()  # a program still alive may hold the output: Enzo lets go of its own end


def strays(mark: str) -> list[int]:
    """Processes that still carry a command's mark in their environment (Linux only)."""
    found: list[int] = []
    if not keeper.LINUX:
        return found
    wanted = f"{RUN_MARK}={mark}".encode()
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            with contextlib.suppress(OSError):  # gone already, or another user's
                if wanted in (entry / "environ").read_bytes().split(b"\0"):
                    found.append(int(entry.name))
    return found


def _env() -> dict[str, str]:
    env = {k: v for k in PASSED_ENV if (v := os.environ.get(k)) is not None}
    env["TERM"] = "dumb"
    env["NO_COLOR"] = "1"
    return env


def _where(folder: str) -> str:
    return "your Enzo folder" if folder in {"", "."} else f"{folder} in your Enzo folder"


def _summary(params: ShellParams) -> str:
    return f"Run this command in {_where(params.folder)}: {params.command}"


def _activity(params: ShellParams) -> str:
    first = params.command.strip().splitlines()[0] if params.command.strip() else ""
    return f"Running a command: {first[:80]}"


def _outbound(params: ShellParams) -> list[Outgoing]:
    """A command can send what it holds anywhere (curl, mail): checked like a message."""
    return [Outgoing(text=params.command, channel="message")]
