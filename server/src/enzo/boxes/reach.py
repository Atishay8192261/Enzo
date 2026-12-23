"""What one command may touch (ADR 0118): the least that the text the user approved needs.

- **Read and run:** the system, the folder the command works in, installed tools, and what the
  command names. The rest of the home folder, other programs' temporary files and other drives are
  closed.
- **Change:** the folder it works in, a temporary folder of its own, and what the command names.
- **Never changed, even when named:** what runs later by itself, outside any box (shell start files,
  autostart places, the folders on ``PATH``).
- **Never opened at all:** Enzo's own folders, and where keys and sign-ins live. A command that
  truly needs one runs outside its box, on a card that says so.
"""

import os
import re
import shlex
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

MAC = sys.platform == "darwin"

#: Where keys and sign-ins live, inside the home folder: closed whatever a command names.
KEYS = (
    ".ssh",
    ".aws",
    ".azure",
    ".cargo/credentials",
    ".cargo/credentials.toml",
    ".config/gcloud",
    ".config/gh",
    ".config/op",
    ".docker",
    ".git-credentials",
    ".gnupg",
    ".gradle/gradle.properties",
    ".m2/settings.xml",
    ".local/share/uv/credentials",
    ".kube",
    ".netrc",
    ".npmrc",
    ".okta",
    ".password-store",
    ".pypirc",
    ".terraform.d",
    ".vault-token",
    ".local/share/keyrings",
    ".mozilla",
    ".config/google-chrome",
    ".config/chromium",
    ".config/microsoft-edge",
    ".config/BraveSoftware",
    "Library/Keychains",
    "Library/Cookies",
    "Library/Messages",
    "Library/Mail",
    "Library/Safari",
    "Library/Application Support/Google",
    "Library/Application Support/Firefox",
    "Library/Application Support/BraveSoftware",
    "Library/Application Support/Microsoft Edge",
    "Library/Application Support/Arc",
)
#: What runs later, outside any box, inside the home folder: never changed, named or not.
LATER = (
    ".bash_login",
    ".bash_logout",
    ".bash_profile",
    ".bashrc",
    ".config/autostart",
    ".config/environment.d",
    ".config/fish",
    ".config/git",
    ".config/nvim",
    ".config/systemd",
    ".emacs",
    ".emacs.d",
    ".envrc",
    ".gitconfig",
    ".local/share/applications",
    ".login",
    ".pam_environment",
    ".profile",
    ".tmux.conf",
    ".vim",
    ".vimrc",
    ".vscode",
    ".xinitrc",
    ".xprofile",
    ".xsession",
    ".zlogin",
    ".zlogout",
    ".zprofile",
    ".zshenv",
    ".zshrc",
    "Library/LaunchAgents",
    "Library/Application Support/Code",
    "Library/Application Support/com.apple.backgroundtaskmanagementagent",
)
#: Where language tools keep what they run, inside the home folder: read, never changed.
TOOLS = (
    ".asdf",
    ".bun",
    ".cargo",
    ".deno",
    ".gitconfig",
    ".config/git",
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
    "go",
    "Library/pnpm",
)
#: Closed outside the home folder: other programs' temporary files, sockets and other drives.
_ELSEWHERE = (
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
#: What every program may write to (``/dev/shm``: how Python's multiprocessing makes its locks).
DEVICES = ("/dev/null", "/dev/zero", "/dev/full", "/dev/tty", "/dev/ptmx", "/dev/pts", "/dev/shm")  # noqa: S108
#: A path in a command's text, wherever it stands (in quotes, after ``=`` or ``>``): from the
#: root, the home folder, or up and out of the folder.
_PATH = re.compile(r"(?<![\w.:/~-])(?:~|\$HOME\b|\$\{HOME\}|\.\.(?=/|$|\s)|/)[^\s'\"`;|&<>()]*")


@dataclass(frozen=True, slots=True)
class Reach:
    """Real paths only: the system compares where a path leads, not how it is written."""

    #: Closed, except for what ``read`` and ``write`` name inside.
    closed: tuple[Path, ...]
    read: tuple[Path, ...]
    write: tuple[Path, ...]
    #: Never opened, whatever ``read`` and ``write`` say.
    never: tuple[Path, ...]
    #: Never changed, whatever ``write`` says.
    fixed: tuple[Path, ...]
    #: What the command's text opened beyond its folder: for the card.
    named: tuple[Path, ...]


def reach_of(command: str, folder: Path, *, top: Path, private: Iterable[Path] = ()) -> Reach:
    """What ``command`` may touch when it runs in ``folder``, inside ``top`` (the Enzo folder or a
    project). ``private``: Enzo's own folders."""
    home, top = Path.home().resolve(), top.resolve()
    read = [home / t for t in TOOLS]
    bins: list[Path] = []
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        if entry.startswith("/") and not home.is_relative_to(bin_ := Path(entry).resolve()):
            bins.append(bin_)  # exactly that folder, not what lies beside it
            if (bin_.parent / "pyvenv.cfg").is_file():  # a Python environment is one whole
                read.append(bin_.parent)
    never = [p.expanduser().resolve() for p in private] + [home / k for k in KEYS]
    fixed = [*(home / f for f in LATER), *(b for b in bins if not b.is_relative_to(top))]
    write, named = [top], []
    for path in named_paths(command, folder):
        if path.is_relative_to(top) or _under(path, never):
            continue
        opened = path
        if home.is_relative_to(path) or _under(path, fixed):  # home, or above it: only to look at
            read.append(path)
        elif path.exists() or MAC:
            write.append(path)
        elif (opened := path.parent).is_dir() and not home.is_relative_to(opened):
            write.append(opened)  # a new file: Linux can only open the folder it goes in
        else:
            continue
        if _under(opened, [home, *map(Path, _ELSEWHERE)]) or home.is_relative_to(opened):
            named.append(opened)
    return Reach(
        closed=(home, *map(Path, _ELSEWHERE)),
        read=tuple(dict.fromkeys([*read, *bins])),
        write=tuple(dict.fromkeys(write)),
        never=tuple(never),
        fixed=tuple(dict.fromkeys(fixed)),
        named=tuple(dict.fromkeys(named)),
    )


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


def openings(reach: Reach, own: Path) -> tuple[list[str], list[str]]:
    """For Linux, which can only open, never close inside what it opened: the folders and files to
    open for reading and for changing, going around everything closed. ``own``: the command's
    temporary folder."""
    never = {str(p) for p in reach.never}
    outside = {str(p) for p in reach.closed} | never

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

    read = [*around(Path("/"), outside), str(own)]
    write = [*DEVICES, str(own)]
    for path in reach.read:
        read += around(path, never)
    for path in reach.write:
        write += around(path, never | {str(p) for p in reach.fixed})
        read += around(path, never)
    return list(dict.fromkeys([*read, *DEVICES])), list(dict.fromkeys(write))


#: How programs say that the system refused them a file.
_REFUSED = re.compile(r"permission denied|operation not permitted|eperm|eacces", re.IGNORECASE)
_OFFLINE = re.compile(
    r"could not resolve|name resolution|nodename nor servname|enotfound|getaddrinfo"
    r"|network is unreachable|failed to connect|couldn't connect|no matching distribution",
    re.IGNORECASE,
)
_IN_OUTPUT = re.compile(r"/[^\s'\"`:;,()\]]+")


@dataclass(frozen=True, slots=True)
class Refusal:
    words: str
    #: Naming a path or asking for the internet may be enough.
    narrower: bool


def refusal(output: str, reach: Reach, *, internet: bool) -> Refusal | None:
    """What the sandbox seems to have kept from a command that failed, from what the command
    printed, and the way on. None when its output does not look like that."""
    lines = output.splitlines()[-200:]
    denied = [line for line in lines if _REFUSED.search(line)]
    paths = [Path(p) for line in denied for p in _IN_OUTPUT.findall(line)]
    keys = [str(p) for p in paths if _under(p, reach.never)]
    if keys:
        return Refusal(
            f"The sandbox kept the command from {_few(keys)}, where keys or Enzo's own files are. "
            "Only a command outside the sandbox can use those.",
            narrower=False,
        )
    inside = [*reach.write, *reach.read]
    closed = [str(p) for p in paths if _under(p, reach.closed) and not _under(p, inside)]
    if closed:
        return Refusal(
            f"The sandbox kept the command from {_few(closed)}. If the task needs it, ask again "
            "with a command that names that path in full.",
            narrower=True,
        )
    if not internet and any(_OFFLINE.search(line) for line in lines):
        return Refusal(
            "The sandbox kept the command off the internet. If the task needs it, ask again with "
            "internet: true.",
            narrower=True,
        )
    if denied:
        return Refusal(
            "The system refused the command something, perhaps because of the sandbox: it reaches "
            "the folder it runs in, installed tools and the paths it names in full.",
            narrower=False,
        )
    return None


def _few(paths: list[str]) -> str:
    return ", ".join(list(dict.fromkeys(paths))[:3])
