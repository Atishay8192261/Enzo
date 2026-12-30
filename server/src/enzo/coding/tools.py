"""The code steps (ADR 0041): Enzo working on the user's own projects, in the "code" toolbox.

- A folder is worked in only once the user granted it (a card naming the exact folder).
- Finding, searching and reading run on their own; reading a file that may hold secrets (``.env``,
  keys) asks first. Everything read is fenced as outside data (§12.4).
- Every change asks with its exact diff on the card (one card per change), pinned to the file as
  it was shown: if the file changed since, nothing is written and Enzo looks again.
- Every command asks with its exact text (``run_command``'s rules: no secrets in its settings, its
  own process group, stopped with the turn). Pushing is ``run_command``'s (ADR 0132 #4).
- git: status, diff and log run on their own; a commit asks with its message, files and diff.
- Each change is noted outside the project, so "undo that" can take it back (ADR 0056 #10).
"""

import contextlib
import difflib
import hashlib
import os
import re
import shlex
import tempfile
from collections import OrderedDict
from collections.abc import Sequence
from pathlib import Path, PurePosixPath
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict, Field
from pydantic.json_schema import SkipJsonSchema

from enzo.boxes.manager import Boxes
from enzo.coding.git import git, head, is_repo
from enzo.coding.notes import ProjectNotes, read_notes
from enzo.coding.projects import Project, ProjectError, Projects, inside, secret_file
from enzo.coding.search import Hit, find, grep, ripgrep
from enzo.coding.undo import ProjectChanges
from enzo.context import turn_var
from enzo.paths import shown
from enzo.tools.gh_git import refuse_setup
from enzo.tools.registry import (
    AlwaysAsks,
    Outgoing,
    Prepared,
    SessionRule,
    Tool,
    plain_words,
    tool,
)
from enzo.tools.shell import (
    DEFAULT_COMMAND_TIMEOUT_S,
    HIDDEN,
    INTERNET,
    MAX_COMMAND_CHARS,
    MAX_COMMAND_TIMEOUT_S,
    OUTSIDE_SANDBOX,
    THIS_COMPUTER,
    WHY_OUTSIDE,
    CommandResult,
    call_run_command,
    card_words,
    check_opens,
    command_rule,
    how_it_ended,
    last_way_out,
    needed,
    opened,
    refuse_hidden,
    refuse_private,
    run,
    space_for,
)

MAX_READ_BYTES = 5_000_000
MAX_WRITE_CHARS = 1_000_000
DEFAULT_LINES = 400
MAX_LINE_CHARS = 2000
#: How many recent turns remember whose project notes they sent.
NOTED_TURNS = 32
MAX_DIFF_LINES = 4000
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
_PROJECT = Field(
    min_length=1, max_length=500, description="The project: its name, number or folder."
)
_PATH = Field(
    min_length=1, max_length=500, description="A path inside the project, like src/app.py."
)


def printable_text(text: str) -> str:
    """Text for a card or a terminal: no control characters (a file's escape codes never
    drive the user's terminal); new lines and tabs stay."""
    return _CONTROL.sub("?", text)


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GrantParams(_Params):
    folder: str = Field(
        min_length=1, max_length=500, description="The folder's full path, e.g. ~/code/app."
    )


class ProjectParams(_Params):
    project: str = _PROJECT


class NoParams(_Params):
    pass


class ProjectOut(BaseModel):
    number: int
    name: str
    folder: str


class ProjectList(BaseModel):
    projects: list[ProjectOut]
    note: str = (
        "Only these folders on this computer can be worked in. Ask to grant another one if needed. "
        "A repository's issues, pull requests and checks are on GitHub, not here: look there."
    )


class FindParams(_Params):
    project: str = _PROJECT
    pattern: str = Field(
        min_length=1,
        max_length=300,
        description="A glob: *.py (any depth), src/**/*.ts, test_*.py.",
    )
    folder: str = Field(default=".", max_length=500, description="Where to look; . is the top.")
    limit: int = Field(default=200, ge=1, le=2000)


class _WithNotes(BaseModel):
    #: Kept whole when a long result is shortened (``ToolRegistry``): the notes are bounded.
    WHOLE_FIELDS: ClassVar[tuple[str, ...]] = ("project_notes",)
    #: The project's AGENTS.md (else CLAUDE.md), with the first fenced step in it each turn.
    project_notes: ProjectNotes | None = Field(default=None, exclude_if=lambda v: v is None)


class Found(_WithNotes):
    project: str
    files: list[str]
    more: bool


class SearchParams(_Params):
    project: str = _PROJECT
    pattern: str = Field(
        min_length=1, max_length=500, description="A regular expression (or text, with fixed)."
    )
    glob: str | None = Field(default=None, max_length=300, description="Only files like *.py.")
    folder: str = Field(default=".", max_length=500, description="Where to look; . is the top.")
    ignore_case: bool = False
    fixed: bool = Field(default=False, description="The pattern is plain text, not a regex.")
    limit: int = Field(default=100, ge=1, le=1000)


class Match(BaseModel):
    path: str
    line: int
    text: str


class Matches(_WithNotes):
    project: str
    matches: list[Match]
    more: bool


class ReadParams(_Params):
    project: str = _PROJECT
    path: str = _PATH
    start_line: int = Field(default=1, ge=1, description="First line to read (1 is the top).")
    lines: int = Field(default=DEFAULT_LINES, ge=1, le=5000, description="How many lines.")


class CodeText(_WithNotes):
    path: str
    #: Lines as ``<number>\t<text>``, like ``cat -n``.
    text: str
    start_line: int
    end_line: int
    total_lines: int


class EditParams(_Params):
    project: str = _PROJECT
    path: str = _PATH
    old_text: str = Field(
        min_length=1,
        description="Exact text to replace, with enough lines around it to appear only once.",
    )
    new_text: str = Field(max_length=MAX_WRITE_CHARS, description="The replacement text.")
    replace_all: bool = Field(default=False, description="Replace every place it appears.")
    #: Pinned by prepare: the file as the card showed it.
    seen: SkipJsonSchema[str | None] = None


class WriteParams(_Params):
    project: str = _PROJECT
    path: str = _PATH
    content: str = Field(max_length=MAX_WRITE_CHARS, description="The whole text of the file.")
    seen: SkipJsonSchema[str | None] = None


class Changed(BaseModel):
    path: str
    lines_added: int
    lines_removed: int


class UndoParams(_Params):
    project: str = _PROJECT
    path: str | None = Field(
        default=None,
        max_length=500,
        description="Only this file's last change by Enzo. Leave out for Enzo's last change to "
        "the project in this chat.",
    )
    #: The change the user was shown, pinned before the call asks (never from the brain).
    change: SkipJsonSchema[str | None] = None


class UndoneCode(BaseModel):
    path: str
    #: What the undo did, in plain words.
    did: str


class CommandParams(_Params):
    project: str = _PROJECT
    command: str = Field(
        min_length=1,
        max_length=MAX_COMMAND_CHARS,
        description="The exact shell command, e.g. pnpm test or uv run pytest -x.",
    )
    folder: str = Field(default=".", max_length=500, description="Folder inside the project.")
    timeout_s: int = Field(default=DEFAULT_COMMAND_TIMEOUT_S * 5, ge=1, le=MAX_COMMAND_TIMEOUT_S)
    internet: bool = INTERNET
    this_computer: bool = THIS_COMPUTER
    hidden: list[str] = HIDDEN
    outside_sandbox: bool = OUTSIDE_SANDBOX
    why_outside: str | None = WHY_OUTSIDE
    opens: SkipJsonSchema[list[str] | None] = None
    github: SkipJsonSchema[bool] = False


class DiffParams(_Params):
    project: str = _PROJECT
    staged: bool = Field(default=False, description="Only what is staged for the next commit.")
    path: str | None = Field(default=None, max_length=500, description="Only this file/folder.")


class LogParams(_Params):
    project: str = _PROJECT
    count: int = Field(default=20, ge=1, le=200)
    path: str | None = Field(default=None, max_length=500)


class GitText(_WithNotes):
    project: str
    output: str


class ProjectCommand(CommandResult, _WithNotes):
    #: Both parents keep a field whole: the notes as well as ``made``.
    WHOLE_FIELDS: ClassVar[tuple[str, ...]] = (
        *CommandResult.WHOLE_FIELDS,
        *_WithNotes.WHOLE_FIELDS,
    )


class CommitParams(_Params):
    project: str = _PROJECT
    message: str = Field(min_length=1, max_length=4000, description="The commit message.")
    files: list[str] = Field(
        min_length=1, max_length=200, description="Exactly the files to commit (paths)."
    )
    seen: SkipJsonSchema[str | None] = None


class Committed(BaseModel):
    project: str
    commit: str
    message: str
    files: list[str]


def code_tools(  # noqa: PLR0915 - closures
    projects: Projects, *, changes: ProjectChanges, private: Sequence[Path] = ()
) -> list[Tool[Any, Any]]:
    """The code steps over the user's granted projects. ``changes``: where each change is noted
    for undo, outside the projects. ``private``: folders a command may never name (Enzo's
    settings, where the user's playbooks are; ADR 0050)."""
    rg = ripgrep()
    boxes = Boxes(private=private)
    #: Per turn, the projects whose notes went with a step already (the latest turns only).
    noted: OrderedDict[str, set[int]] = OrderedDict()

    def notes_once(project: Project) -> ProjectNotes | None:
        """The project's notes with the first fenced step in it this turn, then None. Taken
        when the step's result is made, so a step that failed never used them up."""
        turn = turn_var.get() or ""
        seen = noted.setdefault(turn, set())
        noted.move_to_end(turn)
        while len(noted) > NOTED_TURNS:
            noted.popitem(last=False)
        if project.id in seen:
            return None
        seen.add(project.id)
        return read_notes(project)

    # -- projects ---------------------------------------------------------------------------

    async def prepare_grant(args: GrantParams) -> Prepared[GrantParams]:
        folder = projects.check(args.folder)
        repo = "a git repository" if await is_repo(folder) else "not a git repository"
        detail = "\n".join(
            [
                f"Folder: {folder} ({repo})",
                "Enzo can then find, search and read files in it. Every change, command and "
                "commit still asks you first, with the exact change. Remove it any time with "
                "/projects.",
            ]
        )
        return Prepared(args.model_copy(update={"folder": str(folder)}), detail=detail)

    @tool(
        name="grant_project",
        description=(
            "Ask the user to let Enzo work in a project folder on their computer (code they "
            "want help with). Needed once per folder before any other code step there."
        ),
        requires_approval=True,
        always_asks="it opens a new folder to Enzo",
        summary=lambda a: plain_words(f"Let Enzo work in the folder {_shown(a.folder)}", 200),
        activity=lambda a: plain_words(f"Asking to work in {_shown(a.folder)}"),
        prepare=prepare_grant,
    )
    async def grant_project(args: GrantParams) -> ProjectOut:
        return _out(await projects.grant(args.folder))

    @tool(
        name="list_projects",
        description="The project folders the user lets Enzo work in.",
        activity=lambda _a: "Looking at your projects",
        reads=True,
    )
    async def list_projects(_args: NoParams) -> ProjectList:
        return ProjectList(projects=[_out(p) for p in await projects.all()])

    @tool(
        name="revoke_project",
        description="Stop working in a project folder: Enzo may no longer use it.",
        activity=_revoke_words,
    )
    async def revoke_project(args: ProjectParams) -> ProjectOut:
        return _out(await projects.revoke(args.project))

    # -- finding and reading ----------------------------------------------------------------

    @tool(
        name="find_code_files",
        description=(
            "Find files in a granted project by a glob (*.py, src/**/*.ts). Files git ignores "
            "are left out."
        ),
        untrusted_output=True,
        local_output=True,
        activity=_find_words,
        reads=True,
    )
    async def find_code_files(args: FindParams) -> Found:
        project = await projects.find(args.project)
        folder = _folder(project, args.folder)
        files = await find(project.path, folder, args.pattern, rg=rg)
        return Found(
            project=project.name,
            files=files[: args.limit],
            more=len(files) > args.limit,
            project_notes=notes_once(project),
        )

    @tool(
        name="search_code",
        description=(
            "Search the text of a granted project's files (a regular expression, like grep); "
            "each match with its file and line number. Files git ignores are left out."
        ),
        untrusted_output=True,
        local_output=True,
        activity=_search_words,
        reads=True,
    )
    async def search_code(args: SearchParams) -> Matches:
        project = await projects.find(args.project)
        folder = _folder(project, args.folder)
        hits, more = await grep(
            project.path,
            folder,
            args.pattern,
            glob=args.glob,
            ignore_case=args.ignore_case,
            fixed=args.fixed,
            limit=args.limit,
            rg=rg,
        )
        kept = [_match(h) for h in hits if not secret_file(h.path)]
        return Matches(
            project=project.name, matches=kept, more=more, project_notes=notes_once(project)
        )

    async def prepare_read(args: ReadParams) -> Prepared[ReadParams]:
        project = await projects.find(args.project)
        path = inside(project, args.path)
        if not secret_file(path.name):
            return Prepared(args)
        return Prepared(
            args,
            summary=plain_words(
                f"Read {_rel(project, path)} in {project.name}: files like this often hold "
                "passwords or keys, which would be sent to the AI model",
                200,
            ),
            ask=True,
        )

    @tool(
        name="read_code",
        description=(
            "Read a file of a granted project, with line numbers; start_line and lines read "
            "part of a long file."
        ),
        untrusted_output=True,
        local_output=True,
        activity=lambda a: plain_words(f"Reading {a.path}"),
        prepare=prepare_read,
        reads=True,
    )
    async def read_code(args: ReadParams) -> CodeText:
        project = await projects.find(args.project)
        path = _existing(project, args.path)
        lines = _text(path, args.path).splitlines()
        first = min(args.start_line, max(len(lines), 1))
        chosen = lines[first - 1 : first - 1 + args.lines]
        numbered = "\n".join(
            f"{n}\t{line[:MAX_LINE_CHARS]}" for n, line in enumerate(chosen, first)
        )
        return CodeText(
            path=_rel(project, path),
            text=numbered,
            start_line=first,
            end_line=first + len(chosen) - 1,
            total_lines=len(lines),
            project_notes=notes_once(project),
        )

    # -- changing files ---------------------------------------------------------------------

    def edited(project: Project, args: EditParams) -> tuple[Path, str, str]:
        path = _existing(project, args.path)
        before = _text(path, args.path)
        count = before.count(args.old_text)
        if count == 0:
            msg = f"the text to replace does not appear in {args.path}; read the file again"
            raise ProjectError(msg)
        if count > 1 and not args.replace_all:
            msg = (
                f"the text to replace appears {count} times in {args.path}; add lines around "
                "it so it appears once, or set replace_all"
            )
            raise ProjectError(msg)
        return path, before, before.replace(args.old_text, args.new_text)

    async def prepare_edit(args: EditParams) -> Prepared[EditParams]:
        project = await projects.find(args.project)
        path, before, after = edited(project, args)
        rel = _rel(project, path)
        return Prepared(
            args.model_copy(update={"seen": _pin(project, rel, before)}),
            summary=plain_words(f"Change {rel} in {project.name}", 200),
            detail=_diff(rel, before, after),
            session=_file_rule(project, rel),
        )

    @tool(
        name="edit_code",
        description=(
            "Change a file of a granted project: replace one exact piece of text (read the "
            "file first). The user sees the exact diff on a card. One change per call."
        ),
        requires_approval=True,
        summary=lambda a: plain_words(f"Change {a.path} in {a.project}", 200),
        activity=lambda a: plain_words(f"Editing {a.path}"),
        prepare=prepare_edit,
    )
    async def edit_code(args: EditParams) -> Changed:
        project = await projects.find(args.project)
        path, before, after = edited(project, args)
        rel = _rel(project, path)
        if _pin(project, rel, before) != args.seen:
            raise ProjectError(_CHANGED.format(rel))
        changes.note(project, rel, path.read_bytes(), after.encode("utf-8"), _write_bytes)
        return _changed(rel, before, after)

    async def prepare_write(args: WriteParams) -> Prepared[WriteParams]:
        project = await projects.find(args.project)
        path = inside(project, args.path)
        before = _text(path, args.path) if path.exists() else None
        rel = _rel(project, path)
        verb = "Create" if before is None else "Replace all of"
        return Prepared(
            args.model_copy(update={"seen": _pin(project, rel, before)}),
            summary=plain_words(f"{verb} {rel} in {project.name}", 200),
            detail=_diff(rel, before, args.content),
            session=_file_rule(project, rel),
        )

    @tool(
        name="write_code_file",
        description=(
            "Create a new file in a granted project (or replace a whole file). The user sees "
            "the exact diff on a card. To change part of a file, use edit_code."
        ),
        requires_approval=True,
        summary=lambda a: plain_words(f"Write {a.path} in {a.project}", 200),
        activity=lambda a: plain_words(f"Writing {a.path}"),
        prepare=prepare_write,
    )
    async def write_code_file(args: WriteParams) -> Changed:
        project = await projects.find(args.project)
        path = inside(project, args.path)
        if path.exists() and not path.is_file():
            msg = f"{args.path} is a folder"
            raise ProjectError(msg)
        before = _text(path, args.path) if path.exists() else None
        rel = _rel(project, path)
        if _pin(project, rel, before) != args.seen:
            raise ProjectError(_CHANGED.format(rel))
        path.parent.mkdir(parents=True, exist_ok=True)
        path = inside(project, args.path)  # still inside once its folders exist (no link swap)
        old = path.read_bytes() if path.exists() else None
        changes.note(project, rel, old, args.content.encode("utf-8"), _write_bytes)
        return _changed(rel, before, args.content)

    async def prepare_undo(args: UndoParams) -> Prepared[UndoParams]:
        project = await projects.find(args.project)
        # The file however the brain named it (an absolute path too), as the log names it.
        rel = None if args.path is None else _rel(project, inside(project, args.path))
        change = changes.last(project, rel)
        now, after = changes.check(project, change)
        made = change.kind == "created"
        verb = "take back" if made else "put back the version before"
        return Prepared(
            args.model_copy(update={"change": change.id}),
            summary=plain_words(
                f"Undo Enzo's change to {change.path} in {project.name}: {verb} it", 200
            ),
            detail=_diff(change.path, now, after),
            # An undo asks with its diff every time (ADR 0056 #10); one that removes a file
            # Enzo made says why on the card.
            session=AlwaysAsks("deletes") if made else None,
        )

    @tool(
        name="undo_code_change",
        description=(
            "Undo Enzo's last change to a granted project in this chat (or the last one to one "
            "file): an edit gets its previous version back, a file Enzo made is moved out to "
            "Enzo's trash. Refused if the file changed since. The user sees the diff first. "
            "Use when the user says undo that, put it back, or the change was wrong."
        ),
        requires_approval=True,
        summary=lambda a: plain_words(f"Undo Enzo's last change in {a.project}", 200),
        activity=lambda a: plain_words(f"Undoing the change to {a.path or a.project}"),
        prepare=prepare_undo,
    )
    async def undo_code_change(args: UndoParams) -> UndoneCode:
        if args.change is None:
            msg = "Enzo could not tell which change to undo; say which file"
            raise ProjectError(msg)
        project = await projects.find(args.project)
        path, did = changes.undo(project, args.change, _write_bytes)
        return UndoneCode(path=path, did=did)

    # -- commands ---------------------------------------------------------------------------

    async def prepare_command(args: CommandParams) -> Prepared[CommandParams]:
        project = await projects.find(args.project)
        folder = _folder(project, args.folder)
        refuse_private(args.command, private)
        refuse_setup(args.command)
        if pushes(args.command):
            there = f"cd {shlex.quote(str(folder))} && {args.command}"
            msg = (
                "run_in_project does not push. If the user asked for the push, "
                + call_run_command(there)
            )
            raise ProjectError(msg)
        last_way_out(args)
        args = args.model_copy(update=await needed(args, folder))
        refuse_hidden(args, folder, project.path, private)
        opens = opened(args, folder)
        return Prepared(
            args.model_copy(update={"opens": opens}),
            summary=card_words(_where(args), args, folder, project.path, private),
            session=command_rule(args, folder),
        )

    @tool(
        name="run_in_project",
        description=(
            "Run a shell command in a granted project (tests, a build, a linter) and return "
            "its output and exit code. The user approves the exact command each time. To push, "
            "or open a pull request, use run_command (files toolbox)."
        ),
        requires_approval=True,
        timeout_s=MAX_COMMAND_TIMEOUT_S + 30,
        untrusted_output=True,
        local_output=True,
        summary=lambda a: f"Run this in {_where(a)}: {a.command}",
        activity=lambda a: plain_words(f"Running {a.command.strip().splitlines()[0][:80]}"),
        ended=how_it_ended,
        line=boxes.line.place,
        prepare=prepare_command,
        outbound=lambda a: [Outgoing(text=a.command, channel="message")],
    )
    async def run_in_project(args: CommandParams) -> ProjectCommand:
        project = await projects.find(args.project)
        if pushes(args.command):
            msg = "run_in_project does not push"
            raise ProjectError(msg)
        folder = _folder(project, args.folder)
        check_opens(args.opens, args, folder)
        ran = await run(
            args.command,
            folder,
            args.timeout_s,
            await space_for(args, boxes, folder, project.path),
        )
        return ProjectCommand(**ran.model_dump(), project_notes=notes_once(project))

    # -- git --------------------------------------------------------------------------------

    async def repo(which: str) -> Project:
        project = await projects.find(which)
        if not await is_repo(project.path):
            msg = f"{project.shown} is not the top folder of a git repository"
            raise ProjectError(msg)
        return project

    @tool(
        name="git_status",
        description="A granted project's git branch and changed files.",
        untrusted_output=True,
        local_output=True,
        activity=_status_words,
        reads=True,
    )
    async def git_status(args: ProjectParams) -> GitText:
        project = await repo(args.project)
        out = await git(project.path, "status", "--short", "--branch", "--untracked-files=all")
        return GitText(project=project.name, output=out, project_notes=notes_once(project))

    @tool(
        name="git_diff",
        description="The changes in a granted project not yet committed (or only the staged ones).",
        untrusted_output=True,
        local_output=True,
        activity=_diff_words,
        reads=True,
    )
    async def git_diff(args: DiffParams) -> GitText:
        project = await repo(args.project)
        cmd = ["diff", "--no-ext-diff", "--no-textconv", "--no-color"]
        if args.staged:
            cmd.append("--cached")
        if args.path:
            cmd += ["--", _rel(project, inside(project, args.path, folder_ok=True))]
        out = await git(project.path, *cmd)
        return GitText(project=project.name, output=out, project_notes=notes_once(project))

    @tool(
        name="git_log",
        description="A granted project's latest commits (short hash, date, author, subject).",
        untrusted_output=True,
        local_output=True,
        activity=_log_words,
        reads=True,
    )
    async def git_log(args: LogParams) -> GitText:
        project = await repo(args.project)
        if await head(project.path) is None:
            empty = "(no commits yet)"
            return GitText(project=project.name, output=empty, project_notes=notes_once(project))
        cmd = ["log", f"-n{args.count}", "--no-ext-diff", "--date=short", "--format=%h %ad %an %s"]
        if args.path:
            cmd += ["--", _rel(project, inside(project, args.path, folder_ok=True))]
        out = await git(project.path, *cmd)
        return GitText(project=project.name, output=out, project_notes=notes_once(project))

    async def commit_files(project: Project, files: Sequence[str]) -> list[str]:
        rels = list(dict.fromkeys(_rel(project, inside(project, f)) for f in files))
        status = await git(
            project.path, "status", "--porcelain", "--untracked-files=all", "--", *rels
        )
        if not status.strip():
            msg = "those files have no changes to commit"
            raise ProjectError(msg)
        return rels

    async def commit_view(project: Project, rels: list[str]) -> tuple[str, str]:
        """(pin, card detail): the files' state now, and what the commit holds."""
        base = await head(project.path)
        status = await git(
            project.path, "status", "--porcelain", "--untracked-files=all", "--", *rels
        )
        diff = ""
        if base is not None:
            diff = await git(
                project.path,
                "diff",
                "--no-ext-diff",
                "--no-textconv",
                "--no-color",
                "HEAD",
                "--",
                *rels,
            )
        new = {line[3:] for line in status.splitlines() if line.startswith(("??", "A "))}
        for rel in rels:
            if base is None or rel in new:
                path = project.path / rel
                if path.is_file():
                    diff += _diff(rel, None, _text(path, rel)) + "\n"
        state = [base or ""]
        for rel in rels:
            path = project.path / rel
            state.append(f"{rel}:{_digest(path.read_bytes()) if path.is_file() else '-'}")
        pin = hashlib.sha256("\n".join(state).encode()).hexdigest()[:24]
        return pin, printable_text(status.rstrip()) + "\n\n" + _clip(printable_text(diff))

    async def prepare_commit(args: CommitParams) -> Prepared[CommitParams]:
        project = await repo(args.project)
        rels = await commit_files(project, args.files)
        pin, view = await commit_view(project, rels)
        detail = f"Message:\n{printable_text(args.message)}\n\nFiles:\n{view}"
        n = len(rels)
        return Prepared(
            args.model_copy(update={"files": rels, "seen": pin}),
            summary=plain_words(
                f"Commit {n} file{'s' if n != 1 else ''} in {project.name}: "
                f"“{args.message.splitlines()[0]}”",
                200,
            ),
            detail=detail,
            # Commits stay on this computer: more of them in this project are one kind.
            session=SessionRule(f"commit\n{project.path}", f"commits in {project.shown}"),
        )

    @tool(
        name="git_commit",
        description=(
            "Commit exactly these files of a granted project with this message. The user "
            "approves the message, the files and the diff on a card."
        ),
        requires_approval=True,
        summary=lambda a: plain_words(f"Commit {len(a.files)} files in {a.project}", 200),
        activity=lambda a: plain_words(f"Committing in {a.project}"),
        prepare=prepare_commit,
    )
    async def git_commit(args: CommitParams) -> Committed:
        project = await repo(args.project)
        rels = await commit_files(project, args.files)
        pin, _view = await commit_view(project, rels)
        if pin != args.seen:
            msg = "the files changed after the user saw them; nothing was committed. Ask again."
            raise ProjectError(msg)
        await git(project.path, "add", "-A", "--", *rels)
        await git(project.path, "commit", "-q", "-m", args.message, "--", *rels)
        sha = (await git(project.path, "rev-parse", "--short", "HEAD")).strip()
        return Committed(project=project.name, commit=sha, message=args.message, files=rels)

    return [
        list_projects,
        grant_project,
        revoke_project,
        find_code_files,
        search_code,
        read_code,
        edit_code,
        write_code_file,
        undo_code_change,
        run_in_project,
        git_status,
        git_diff,
        git_log,
        git_commit,
    ]


_CHANGED = "{} changed after the user saw the change; nothing was written. Read it and try again."
_PUSH = re.compile(r"(^|[\s;&|(`])git(\s+-\S+(\s+\S+)?)*\s+push\b")


def pushes(command: str) -> bool:
    """The command pushes with git (as far as its text shows; the user still sees it)."""
    if _PUSH.search(command):
        return True
    try:
        words = shlex.split(command, comments=False)
    except ValueError:
        words = command.split()
    return "git" in {PurePosixPath(w).name for w in words} and "push" in words


def _file_rule(project: Project, rel: str) -> SessionRule:
    """Changes to one file of one project are one kind (ADR 0049); each still shows its diff in
    the chat's step and the project's git diff."""
    return SessionRule(f"file\n{project.path / rel}", f"changes to {rel} in {project.shown}")


def _revoke_words(a: ProjectParams) -> str:
    return f"Removing the project {a.project}"


def _find_words(a: FindParams) -> str:
    return f"Looking for {a.pattern} in {a.project}"


def _search_words(a: SearchParams) -> str:
    return f"Searching {a.project} for “{a.pattern}”"


def _status_words(a: ProjectParams) -> str:
    return f"Checking what changed in {a.project}"


def _diff_words(a: DiffParams) -> str:
    return f"Looking at the changes in {a.project}"


def _log_words(a: LogParams) -> str:
    return f"Reading the history of {a.project}"


def _shown(folder: str) -> str:
    return shown(Path(folder)) if folder.startswith("/") else folder


def _out(p: Project) -> ProjectOut:
    return ProjectOut(number=p.id, name=p.name, folder=p.shown)


def _folder(project: Project, folder: str) -> Path:
    path = inside(project, folder, folder_ok=True)
    if not path.is_dir():
        msg = f"{folder} is not a folder in {project.name}"
        raise ProjectError(msg)
    return path


def _existing(project: Project, relative: str) -> Path:
    path = inside(project, relative)
    if not path.is_file():
        msg = f"{relative} is not a file in {project.name}"
        raise ProjectError(msg)
    return path


def _rel(project: Project, path: Path) -> str:
    return path.relative_to(project.path).as_posix() or "."


def _where(args: CommandParams) -> str:
    return args.project if args.folder in {"", "."} else f"{args.folder} in {args.project}"


def _text(path: Path, shown_as: str) -> str:
    if path.stat().st_size > MAX_READ_BYTES:
        msg = f"{shown_as} is larger than {MAX_READ_BYTES // 1_000_000} MB"
        raise ProjectError(msg)
    try:
        return path.read_bytes().decode("utf-8")
    except UnicodeDecodeError as exc:
        msg = f"{shown_as} is not a text file"
        raise ProjectError(msg) from exc


def _match(h: Hit) -> Match:
    return Match(path=h.path, line=h.line, text=h.text)


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _pin(project: Project, rel: str, text: str | None) -> str:
    raw = f"{project.path}\0{rel}\0{'-' if text is None else _digest(text.encode())}"
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


def _diff(rel: str, before: str | None, after: str) -> str:
    """A unified diff, as git shows it, safe to print."""
    old = [] if before is None else before.splitlines(keepends=True)
    lines = list(
        difflib.unified_diff(
            old,
            after.splitlines(keepends=True),
            fromfile="/dev/null" if before is None else f"a/{rel}",
            tofile=f"b/{rel}",
        )
    )
    text = "".join(line if line.endswith("\n") else f"{line}\n" for line in lines)
    return _clip(printable_text(text.rstrip("\n") or "(no change)"))


def _clip(text: str) -> str:
    lines = text.splitlines()
    if len(lines) <= MAX_DIFF_LINES:
        return text
    return "\n".join([*lines[:MAX_DIFF_LINES], f"… {len(lines) - MAX_DIFF_LINES} more lines"])


def _changed(rel: str, before: str | None, after: str) -> Changed:
    added = removed = 0
    for line in difflib.unified_diff((before or "").splitlines(), after.splitlines(), lineterm=""):
        if line.startswith("+") and not line.startswith("+++"):
            added += 1
        elif line.startswith("-") and not line.startswith("---"):
            removed += 1
    return Changed(path=rel, lines_added=added, lines_removed=removed)


def _write_bytes(path: Path, data: bytes) -> None:
    """Write fully or not at all, keeping who may read or run the file (a script stays runnable).
    Never setuid, setgid or sticky: those were given to the old words, not to these."""
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
        raise
