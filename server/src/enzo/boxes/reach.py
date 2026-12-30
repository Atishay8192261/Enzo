"""What one command may touch (ADR 0118): the least that the text the user approved needs.

- **Read and run:** the system, the folder the command works in, installed tools, and what the
  command names. The rest of the home folder, other programs' temporary files and other drives are
  closed.
- **Change:** the folder it works in, a temporary folder of its own, and what the command names.
- **Hidden files are closed by themselves, also when named** (a name that starts with a dot, and
  ``~/Library`` on a Mac): programs keep keys there, and what runs later by itself. No list of
  known keys is ever complete, so the rule is turned around: a short list of tool folders is
  open for reading, and any other hidden file only when the user said yes to reading that one.
- **Never opened at all:** Enzo's own folders, and the best known places for keys and sign-ins. A
  command that truly needs one runs outside its box, on a card that says so.
"""

import os
import re
import shlex
import subprocess
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from enzo import programs

MAC = sys.platform == "darwin"

#: Where keys and sign-ins live, inside the home folder: closed even to a yes for a hidden file.
KEYS = (
    ".aws",
    ".azure",
    ".bitcoin",
    ".boto",
    ".cargo/credentials",
    ".cargo/credentials.toml",
    ".claude/.credentials.json",
    ".codex/auth.json",
    ".config/BraveSoftware",
    ".config/chromium",
    ".config/gcloud",
    ".config/gh",
    ".config/git/credentials",
    ".config/google-chrome",
    ".config/hub",
    ".config/microsoft-edge",
    ".config/op",
    ".config/rclone",
    ".config/sops",
    ".docker",
    ".electrum",
    ".ethereum",
    ".git-credentials",
    ".gnupg",
    ".gradle/gradle.properties",
    ".cache/huggingface/token",
    ".kube",
    ".local/share/keyrings",
    ".local/share/uv/credentials",
    ".m2/settings.xml",
    ".mozilla",
    ".netrc",
    ".npmrc",
    ".oci",
    ".okta",
    ".ollama",
    ".password-store",
    ".pypirc",
    ".s3cfg",
    ".ssh",
    ".terraform.d",
    ".vault-token",
    "Library/Application Support/Arc",
    "Library/Application Support/BraveSoftware",
    "Library/Application Support/Firefox",
    "Library/Application Support/Google",
    "Library/Application Support/Microsoft Edge",
    "Library/Cookies",
    "Library/Keychains",
    "Library/Mail",
    "Library/Messages",
    "Library/Safari",
)
#: Where language tools keep what they run, inside the home folder: read, never changed.
TOOLS = (
    ".asdf",
    ".bun",
    ".cargo/bin",
    ".cargo/registry",
    ".config/git/attributes",
    ".config/git/ignore",
    ".deno",
    ".local/bin",
    ".local/lib",
    ".local/pipx",
    ".local/share/mise",
    ".local/share/pnpm",
    ".local/share/uv",
    ".nvm",
    ".pyenv",
    ".rbenv",
    ".rustup",
    ".sdkman",
    ".volta",
    "Applications",
    "Library/Python",
    "Library/pnpm",
    "go",
)
#: Closed outside the home folder: other programs' temporary files, sockets and other drives.
OPEN_PLACES = (
    "/dev/shm",  # noqa: S108
    "/tmp",  # noqa: S108
    "/var/tmp",  # noqa: S108
    "/private/tmp",
    "/private/var/tmp",
    "/private/var/folders",
    "/Volumes",
    "/mnt",
    "/media",
    f"/run/user/{os.getuid()}",
)
#: The system and installed programs: what runs later comes from here, so it is never changed.
KEPT_FROM_BOXES = (
    "/Applications",
    "/Library",
    "/System",
    "/bin",
    "/boot",
    "/dev",
    "/etc",
    "/home/linuxbrew",
    "/lib",
    "/lib64",
    "/nix",
    "/opt",
    "/private/etc",
    "/private/var",
    "/sbin",
    "/snap",
    "/usr",
    "/var",
)
#: What every program may write to.
DEVICES = ("/dev/null", "/dev/zero", "/dev/full", "/dev/tty", "/dev/ptmx", "/dev/pts")
#: Where Linux programs share memory (Python's multiprocessing makes its locks there).
SHARED_MEMORY = Path("/dev/shm")  # noqa: S108
#: Hidden files that say nothing about anyone and run nothing.
HARMLESS = (
    ".DS_Store",
    ".directory",
    ".editorconfig",
    ".gitattributes",
    ".gitignore",
    ".gitkeep",
    ".localized",
)
#: A path in a command's text, wherever it stands (in quotes, after ``=`` or ``>``): from the
#: root, the home folder, or up and out of the folder.
_PATH = re.compile(r"(?<![\w.:/~-])(?:~|\$HOME\b|\$\{HOME\}|\.\.(?=/|$|\s)|/)[^\s'\"`;|&<>()]*")


class NotOpenedError(Exception):
    """A folder that cannot be opened as asked: the command is not run."""


@dataclass(frozen=True, slots=True)
class Reach:
    """Real paths only: the system compares where a path leads, not how it is written."""

    #: Closed, except for what the others name inside.
    closed: tuple[Path, ...]
    #: The Enzo folder or the project: open whole, its own hidden files too.
    top: Path
    #: Installed tools.
    tools: tuple[Path, ...]
    #: What the command names: to read and change, without the hidden files inside.
    named: tuple[Path, ...]
    #: Hidden files the user said yes to: read, never changed.
    hidden: tuple[Path, ...]
    #: Never opened, whatever the others say.
    never: tuple[Path, ...]
    #: Never changed, whatever the others say.
    fixed: tuple[Path, ...]


def is_hidden(path: Path) -> bool:
    """A name on the way to ``path`` starts with a dot, or it is in ``~/Library``."""
    home = Path.home().resolve()
    parts = path.relative_to(home).parts if path.is_relative_to(home) else path.parts
    library = path.is_relative_to(home) and parts[:1] == ("Library",)
    return library or any(part.startswith(".") for part in parts)


def reach_of(
    command: str,
    folder: Path,
    *,
    top: Path,
    private: Iterable[Path] = (),
    hidden: Iterable[Path] = (),
) -> Reach:
    """What ``command`` may touch when it runs in ``folder``, inside ``top`` (the Enzo folder or a
    project). ``private``: Enzo's own folders. ``hidden``: the hidden files the user said yes to."""
    home, top = Path.home().resolve(), top.resolve()
    tools, fixed = [home / t for t in TOOLS], [home / t for t in TOOLS]
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        if entry.startswith("/") and not home.is_relative_to(bin_ := Path(entry).resolve()):
            # Exactly that folder, not what lies beside it; a Python environment is one whole.
            whole = (bin_.parent / "pyvenv.cfg").is_file() or (bin_.parent / "conda-meta").is_dir()
            tools.append(bin_.parent if whole else bin_)
            if not bin_.is_relative_to(top):
                fixed.append(tools[-1])
    never = never_opened(private)
    named = []
    for path in named_paths(command, folder):
        if path.is_relative_to(top) or is_hidden(path):
            continue
        if home.is_relative_to(path) or path in _ROOTS:
            continue  # the home folder, one above it, /tmp: their names can be seen, no more
        closed = _under(path, map(Path, OPEN_PLACES))
        if _under(path, [*never, SHARED_MEMORY]) or (
            _under(path, map(Path, KEPT_FROM_BOXES)) and not closed
        ):
            continue
        opened = path
        if not path.exists() and not MAC:  # Linux can only open the folder a new file goes in
            opened = path.parent
            if not opened.is_dir() or home.is_relative_to(opened) or opened in _ROOTS:
                continue
        named.append(opened)
    return Reach(
        closed=(home, *map(Path, OPEN_PLACES)),
        top=top,
        tools=tuple(dict.fromkeys(tools)),
        named=tuple(dict.fromkeys(named)),
        hidden=tuple(p for p in dict.fromkeys(hidden) if not _under(p, never)),
        never=tuple(never),
        fixed=tuple(dict.fromkeys(fixed)),
    )


#: Never opened whole for one new file in them.
_ROOTS = {Path("/"), *map(Path, OPEN_PLACES)}


def never_opened(private: Iterable[Path]) -> list[Path]:
    home = Path.home().resolve()
    return [p.expanduser().resolve() for p in private] + [home / k for k in KEYS]


def hidden_names(command: str, folder: Path, *, top: Path) -> list[Path]:
    """The hidden files outside ``top`` that ``command`` names and that no tool list opens."""
    home, top = Path.home().resolve(), top.resolve()
    tools = [home / t for t in TOOLS]
    return [
        path
        for path in named_paths(command, folder)
        if is_hidden(path) and path.exists() and not _under(path, [top, *tools])
    ]


def _under(path: Path, folders: Iterable[Path]) -> bool:
    return any(path.is_relative_to(f) for f in folders)


def named_paths(command: str, folder: Path) -> Iterator[Path]:
    """The paths outside its folder that ``command`` names, as they are on disk."""
    try:
        words = shlex.split(command, comments=True)  # "my file.csv" stays one path
    except ValueError:
        words = []
    found = {w.partition("=")[2] if w.startswith("-") else w for w in words}
    texts = [w for w in found if _PATH.match(w) and "\n" not in w]
    texts += [m.group(0) for m in _PATH.finditer(re.sub(r"\\(.)", r"\1", command))]
    home = str(Path.home())
    for text in dict.fromkeys(texts):
        plain = re.sub(r"^(?:~(?=/|$)|\$HOME\b|\$\{HOME\})", lambda _: home, text)
        plain = re.split(r"[*?\[{]", plain, maxsplit=1)[0]  # ~/Downloads/*.pdf names the folder
        if plain.startswith("~") or not plain:
            continue
        path = Path(os.path.normpath(folder / plain))
        yield path.resolve()


def openings(reach: Reach, own: Path, given: Iterable[Path]) -> tuple[list[str], list[str]]:
    """For Linux, which can only open, never close inside what it opened: the folders and files to
    open for reading and for changing, going around everything closed. ``own``: the command's own
    folder, with ``tmp`` in it. ``given``: what it may read there."""
    never = {str(p) for p in reach.never}
    fixed = {str(p) for p in reach.fixed}

    def around(path: Path, shut: set[str]) -> Iterator[str]:
        name = str(path)
        if any(name == s or name.startswith(f"{s}/") for s in shut):
            return
        if not any(s.startswith(name.rstrip("/") + "/") for s in shut):
            yield name
            return
        try:
            entries = list(os.scandir(path))
        except OSError:
            return
        for entry in entries:
            if not entry.is_symlink():  # what a link leads to is opened, or not, where it is
                yield from around(Path(entry.path), shut)

    read = [*around(Path("/"), {str(p) for p in reach.closed} | never)]
    read += map(str, given)
    write = [*DEVICES, str(own / "tmp"), *around(reach.top, never | fixed)]
    for path in (reach.top, *reach.tools, *reach.hidden):
        read += around(path, never)
    for path in reach.named:
        opened = list(around(path, never | fixed | _hidden_in(path)))
        read, write = read + opened, write + opened
    if _nobody_shares_memory():
        write.append(str(SHARED_MEMORY))
    return list(dict.fromkeys([*read, *write])), list(dict.fromkeys(write))


#: How long looking for hidden files in a folder that a command names may take.
_LOOK_S = 10


def _hidden_in(folder: Path) -> set[str]:
    """The hidden files at any depth in ``folder`` (a repository's ``.git``, ``.env``)."""
    if not folder.is_dir():
        return set()
    args = ["find", str(folder), "-mindepth", "1", "-name", ".*", "-prune", "-print0"]
    try:
        done = programs.run(args, capture_output=True, check=False, timeout=_LOOK_S)
    except subprocess.TimeoutExpired:
        msg = f"{folder} holds too much to look through for hidden files; name a folder inside it"
        raise NotOpenedError(msg) from None
    names = [os.fsdecode(name) for name in done.stdout.split(b"\0") if name]
    return {name for name in names if os.path.basename(name) not in HARMLESS}


def _nobody_shares_memory() -> bool:
    """No other program has memory there that this user can open. A folder is opened whole, so
    otherwise the command could read and change a running program's memory (a database's)."""
    try:
        names = os.listdir(SHARED_MEMORY)
        return not any(os.access(SHARED_MEMORY / n, how) for n in names for how in (4, 2))
    except OSError:
        return False


#: How programs say that the system refused them a file.
_REFUSED = re.compile(r"permission denied|operation not permitted|eperm|eacces", re.IGNORECASE)
_OFFLINE = re.compile(
    r"could not resolve|name resolution|nodename nor servname|enotfound|getaddrinfo"
    r"|network is unreachable|failed to connect|couldn't connect|no matching distribution",
    re.IGNORECASE,
)
_THIS_COMPUTER = re.compile(r"localhost|127\.0\.0\.1|::1", re.IGNORECASE)
_CONNECTING = re.compile(r"socket|connect", re.IGNORECASE)
_IN_OUTPUT = re.compile(r"(?<![\w.~-])/[^\s'\"`:;,()\]]+")


@dataclass(frozen=True, slots=True)
class Refusal:
    words: str
    #: Naming a path or asking for the internet may be enough.
    narrower: bool


def refusal(output: str, reach: Reach, *, internet: bool, this_computer: bool) -> Refusal | None:
    """What the sandbox seems to have kept from a command that failed, from what the command
    printed, and the way on. None when its output does not look like that."""
    lines = output.splitlines()[-200:]
    # "/bin/sh: line 1: /etc/x: Permission denied": the program's own name is not what was refused.
    denied = [re.sub(r"^/[^\s:]+: ", "", line) for line in lines if _REFUSED.search(line)]
    paths = [Path(p) for line in denied for p in _IN_OUTPUT.findall(line)]
    outside = [p for p in paths if not _under(p, [reach.top])]
    roots = _ROOTS | {Path.home().resolve()}
    kept_from = [
        (
            [p for p in paths if _under(p, reach.never)],
            "{}, where keys or Enzo's own files are. Only a command outside the sandbox can use "
            "those.",
            False,
        ),
        (
            [p for p in paths if _under(p, [*reach.hidden, *reach.tools, *reach.fixed])],
            "{}: it may read and run what is there, never change it or get rights from it.",
            False,
        ),
        (
            [p for p in outside if is_hidden(p)],
            "{}: hidden files, where programs keep settings and keys. If the task needs to read "
            "one, ask again with it in `hidden`.",
            True,
        ),
        (
            [p for p in outside if p.parent in roots and not p.exists()],
            "making {}. Use $TMPDIR for a temporary file, the folder the command runs in, or a "
            "folder that it names.",
            True,
        ),
        (
            [p for p in outside if _under(p, reach.closed) and not _under(p, reach.named)],
            "{}. If the task needs it, ask again with a command that names that path in full.",
            True,
        ),
    ]
    for found, words, narrower in kept_from:
        if found:
            return Refusal(
                f"The sandbox kept the command from {words.format(_few(found))}", narrower
            )
    text = "\n".join(lines)
    if denied and re.search(r"unix:|\.sock\b", text):
        return Refusal(
            "The sandbox kept the command from a program on this computer that would act for it "
            "(Docker is one). Only a command outside the sandbox can use it.",
            narrower=False,
        )
    if not this_computer and denied and _THIS_COMPUTER.search(text):
        return Refusal(
            "The sandbox kept the command from programs on this computer. If the task needs one "
            "(a local database, a server it starts), ask again with this_computer: true.",
            narrower=True,
        )
    offline = _OFFLINE.search(text) or (denied and _CONNECTING.search(text))
    if offline and not internet and not this_computer:
        return Refusal(
            "The sandbox kept the command off the network. If the task needs it, ask again "
            "with internet: true, or this_computer: true for a program on this computer.",
            narrower=True,
        )
    if denied:
        return Refusal(
            "The system refused the command something, perhaps because of the sandbox: it reaches "
            "the folder it runs in, installed tools and the paths it names in full.",
            narrower=False,
        )
    return None


def _few(paths: list[Path]) -> str:
    return ", ".join(list(dict.fromkeys(map(str, paths)))[:3])
