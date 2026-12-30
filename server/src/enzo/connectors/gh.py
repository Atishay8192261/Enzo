"""GitHub through the ``gh`` command already on this computer (ADR 0132).

When no GitHub account is connected in Enzo, the "github" toolbox holds one tool that looks things
up with ``gh``, as whoever is signed in there. Looking needs no card, like a connected account's
reads, so only what cannot change anything runs here: a fixed list of ``gh`` commands, started
without a shell, never a page in a browser, never a wait, and never another address than GitHub's.
A change (an issue, a push, a pull request) is a ``run_command``, which asks with its exact text."""

import re
import shlex
import tempfile
from itertools import pairwise
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from enzo.boxes.manager import Boxes, Space
from enzo.tools.focus import NOT_CONNECTED
from enzo.tools.gh_git import installed
from enzo.tools.registry import Outgoing, Tool, tool
from enzo.tools.shell import call_run_command, run

LOOK = "look_on_github"
#: ``gh`` commands that only read.
READS = {
    "issue": frozenset({"list", "view", "status"}),
    "label": frozenset({"list"}),
    "pr": frozenset({"list", "view", "status", "diff", "checks"}),
    "release": frozenset({"list", "view"}),
    "repo": frozenset({"list", "view"}),
    "run": frozenset({"list", "view"}),
    "search": frozenset({"code", "commits", "issues", "prs", "repos"}),
    "workflow": frozenset({"list", "view"}),
}
#: ``gh api`` reads one address under ``repos/``: any flag but these could send or change.
_API_PATH = re.compile(r"/?repos/[A-Za-z0-9-]+/[\w.-]+(/[\w./-]*)?(\?[\w=&%.:+-]*)?", re.ASCII)
_API_FLAGS = {"--jq": 1, "-q": 1, "--paginate": 0}
#: With one of these it changes something.
_API_CHANGES = frozenset({"-X", "--method", "-f", "--raw-field", "-F", "--field", "--input"})
#: Opens a browser, or waits.
_NOT_HERE = frozenset({"-w", "--web", "--watch"})
#: A short flag stands alone, so nothing hides behind another one (``-cw``, ``-cRevil.com/a/b``).
_SHORT = re.compile(r"-[A-Za-z]|-L\d+", re.ASCII)
#: A repository on github.com: a name with another computer in front would be asked there.
_REPO = re.compile(r"(?!-)(?:(?:https://)?github\.com/)?(?:[A-Za-z0-9-]+/)?[\w.-]+", re.ASCII)
#: The flags of ``repo view`` that take the next word. Any other word there names the repository.
_VIEW_TAKES = frozenset({"-b", "--branch", "--json", "-q", "--jq", "-t", "--template"})
_NEEDS_SIGN_IN = 4
_TIMEOUT_S = 60
#: ``gh`` has no command that lists commits, and 30 of them are 110,000 characters of raw JSON,
#: which a small model reads until it gives up (measured, ADR 0132): one line each instead, with the
#: day it landed, which is what ``since`` goes by.
_COMMITS = re.compile(r"/?repos/[^/?]+/[^/?]+/commits/?(\?.*)?")
_ONE_LINE = '.[] | [.sha[0:7], .commit.committer.date, (.commit.message | split("\\n")[0])] | @tsv'
#: Without a repository, gh takes the one of the folder it runs in, and here there is none.
_WHICH = (
    'No repository was named. Run look_on_github with ["repo", "list"], pick the one the user '
    "means, then ask again with -R owner/name. Ask the user only if several fit."
)
#: Any other ``gh api`` answer longer than this, without ``--jq``, is refused.
_MOST_UNFILTERED = 12_000


class LookParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    args: list[str] = Field(
        min_length=2,
        max_length=40,
        description='The words after gh, each its own item: ["issue", "list", "-R", "owner/name"].',
    )


class Looked(BaseModel):
    exit_code: int | None
    output: str
    timed_out: bool


class NotALookError(ValueError):
    """A ``gh`` command this tool does not run."""


def tidy(args: list[str]) -> list[str]:
    """``args`` with a ``gh api`` address given in pieces (``repos``, ``o/r/commits``, ``?since=…``)
    put together, and a list of commits kept to one line each."""
    if args[0] != "api":
        return args
    flags = next((i for i, word in enumerate(args) if word[:1] == "-"), len(args))
    address = "/".join(args[1:flags]).replace("/?", "?")
    rest = args[flags:]
    if _COMMITS.fullmatch(address) and not {"--jq", "-q"} & set(rest):
        rest = [*rest, "--jq", _ONE_LINE]
    return ["api", address, *rest]


def check(args: list[str]) -> None:
    """Refuses anything but a look on GitHub itself."""
    if args[0] == "api":
        _check_api(args[1:])
        return
    if args[0] in READS and args[1] not in READS[args[0]]:
        looks = "/".join(sorted(READS[args[0]]))
        raise NotALookError(_change(args, f" ({args[0]}: {looks})"))
    if args[0] not in READS:
        known = "; ".join(f"{group} {'/'.join(sorted(names))}" for group, names in READS.items())
        msg = (
            f"gh {args[0]} {args[1]} is not one of the commands that only look: {known}; "
            "api repos/owner/name/... (commits: api repos/owner/name/commits)"
        )
        raise NotALookError(msg)
    repositories = _repositories(args)
    for repo in repositories:
        if not _REPO.fullmatch(repo):
            msg = f"{repo} is not a repository on GitHub: write owner/name"
            raise NotALookError(msg)
    # --web=true reads as --web true.
    for word in (part for w in args[2:] for part in (w.split("=", 1) if w[:2] == "--" else [w])):
        if word in _NOT_HERE:
            msg = f"{word} is not possible here: nothing opens or waits. Leave it out."
            raise NotALookError(msg)
        if word[:1] == "-" and word[:2] != "--" and not _SHORT.fullmatch(word):
            msg = f"write the flag and the value of {word} apart"
            raise NotALookError(msg)
        # A search's words are only words; anywhere else, an address is where gh asks.
        if args[0] != "search" and "://" in word and not word.startswith("https://github.com/"):
            msg = "only addresses on https://github.com/ are looked up"
            raise NotALookError(msg)
    anywhere = args[0] == "search" or args[:2] == ["repo", "list"]
    by_address = any(w.startswith("https://github.com/") for w in args[2:])
    if not anywhere and not repositories and not by_address:
        raise NotALookError(_WHICH)


def _change(args: list[str], looks: str = "") -> str:
    """A change is a command the user approves: said with the exact calls that make it."""
    return (
        f"{LOOK} only looks{looks}, so nothing changed yet. Enzo can do it: "
        f"{call_run_command(shlex.join(['gh', *args]))}"
    )


def _repositories(args: list[str]) -> list[str]:
    """Every word ``gh`` could take as a repository, and so as the computer to ask, read the way
    ``gh`` reads its words: a flag's value is the next word, even one that looks like a flag."""
    words = args[2:]
    named = [w.partition("=")[2] for w in words if w.startswith("--repo=")]
    named += [w for before, w in pairwise(words) if before in {"-R", "--repo"}]
    if args[:2] == ["repo", "view"]:
        rest = iter(words)
        for word in rest:
            if word in _VIEW_TAKES:
                next(rest, None)
            elif word[:1] != "-":
                named.append(word)
            elif word == "--":  # flags end here: what follows is the repository
                named += rest
    return named


def _check_api(args: list[str]) -> None:
    if not _API_PATH.fullmatch(args[0]) or ".." in args[0]:
        msg = "gh api only reads one address here, as one item: repos/owner/name/commits"
        raise NotALookError(msg)
    rest = args[1:]
    while rest:
        takes = _API_FLAGS.get(rest[0])
        if rest[0].partition("=")[0] in _API_CHANGES:
            raise NotALookError(_change(["api", *args]))
        if takes is None:
            msg = f"gh api only takes --jq and --paginate here, not {rest[0]}"
            raise NotALookError(msg)
        rest = rest[1 + takes :]


def _activity(p: LookParams) -> str:
    return f"Looking on GitHub: {' '.join(p.args[:2])}"


def _outbound(p: LookParams) -> list[Outgoing]:
    return [Outgoing(text=" ".join(p.args), channel="search")]


def gh_tools() -> list[Tool[Any, Any]]:
    """The one tool. Whether ``gh`` is installed and signed in shows when it is used: both can
    change at any time, and without the tool a brain searches the web for a private repository."""

    @tool(
        name=LOOK,
        description=(
            "Look something up on GitHub with the gh command, signed in as the user: repositories "
            "(private ones too, which the web and pages never show), issues, pull requests, "
            "checks, commits, releases. "
            "It only reads and needs no approval. Name the repository with -R owner/name; when "
            "the user gave only its name, find the owner with repo list first. Examples: "
            "issue list -R o/r; pr view 12 -R o/r --comments; pr checks 12 -R o/r; "
            "run list -R o/r -L 5, then run view ID -R o/r --log-failed for why one failed; "
            "api repos/o/r/commits?since=2026-01-31T00:00:00Z for what changed since a day. "
            "The time in an issue or pull request list is its last change, not when it was opened. "
            "To change something (open an issue, clone, commit, push, open a pull request), use "
            "run_command (files toolbox) with gh or git: the user approves each one."
        ),
        timeout_s=_TIMEOUT_S + 30,
        untrusted_output=True,
        activity=_activity,
        outbound=_outbound,
    )
    async def look_on_github(p: LookParams) -> Looked:
        args = tidy(p.args)
        check(args)
        program = installed()
        if program is None:
            raise ValueError(NOT_CONNECTED["github"])
        words = shlex.join([program, *args])
        with tempfile.TemporaryDirectory() as folder:
            # Outside the sandbox: the words are checked above, gh itself is the user's, and it
            # needs its own sign-in.
            space = Space(Boxes(), Path(folder), outside_sandbox=True)
            done = await run(words, Path.home(), _TIMEOUT_S, space)
        if done.exit_code == _NEEDS_SIGN_IN or (done.exit_code and "gh auth login" in done.output):
            raise ValueError(NOT_CONNECTED["github"])
        filtered = {"--jq", "-q"} & set(args)
        if args[0] == "api" and not filtered and len(done.output) > _MOST_UNFILTERED:
            msg = (
                f"The answer is {len(done.output):,} characters. Ask again with --jq for only what "
                "you need, for example --jq '.[] | [.name, .state] | @tsv'"
            )
            raise ValueError(msg)
        return Looked(exit_code=done.exit_code, output=done.output, timed_out=done.timed_out)

    return [look_on_github]
