"""The user's own playbooks (decision 2026-12-03, ADR 0050).

Plain Markdown files in ``~/.config/enzo/skills`` (``Settings.config_dir / "skills"``), in the same
format as the built-in ones (ADR 0039). A file there overrides the built-in playbook of the same
name; built-ins stay as read-only defaults. Every install starts with the folder empty.

The folder is out of reach of Enzo's file tools, commands and web pages (each has its own guard):
a playbook changes only by the user's own hand (their editor, ``/playbooks``) or through
``save_playbook``, which always asks with the exact file and its diff on a card.
"""

import difflib
import hashlib
import logging
import os
import tempfile
import time
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.json_schema import SkipJsonSchema

from enzo.paths import private_dir, shown
from enzo.skills import _NAME, Skill, SkillError, builtin_skills, parse, skill_tools
from enzo.tools.registry import Prepared, Tool, ToolRegistry, plain_words, tool

log = logging.getLogger("enzo.skills")

MAX_PLAYBOOK_CHARS = 20_000


class PlaybookError(Exception):
    """A playbook that cannot be read, saved or deleted as asked."""


@dataclass(frozen=True, slots=True)
class Entry:
    name: str
    #: "yours": a file in the user's folder; "built-in": Enzo's default.
    source: Literal["yours", "built-in"]
    #: The playbook, when it loads (None: the user's file has a problem, see ``error``).
    skill: Skill | None
    #: A user file that replaces the built-in playbook of the same name.
    replaces_builtin: bool = False
    path: Path | None = None
    error: str | None = None


class Playbooks:
    """The playbooks Enzo follows: the user's files over the built-in defaults."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self._stamp: tuple[tuple[str, int], ...] | None = None

    # ---- reading ------------------------------------------------------------------------

    def entries(self) -> list[Entry]:
        builtins = {s.name: s for s in builtin_skills()}
        mine = {path.stem: path for path in self._files()}
        out: list[Entry] = []
        for name in sorted(builtins.keys() | mine.keys()):
            path = mine.get(name)
            if path is None:
                out.append(Entry(name, "built-in", builtins[name]))
                continue
            try:
                skill, error = parse(name, path.read_text(encoding="utf-8")), None
            except (SkillError, OSError, UnicodeDecodeError) as exc:
                skill, error = None, str(exc)
            out.append(Entry(name, "yours", skill, name in builtins, path, error))
        return out

    def skills(self) -> list[Skill]:
        """The ones Enzo follows: a user file that does not load leaves the built-in in place."""
        builtins = {s.name: s for s in builtin_skills()}
        chosen: list[Skill] = []
        for e in self.entries():
            if e.skill is not None:
                chosen.append(e.skill)
            elif e.name in builtins:
                chosen.append(builtins[e.name])
        return chosen

    def text(self, name: str) -> tuple[str, Entry, str | None]:
        """The file's text as it is now (the user's file, else the built-in's), and the hash of
        exactly those bytes to send back with a change (None: the built-in, no file)."""
        entry = self._entry(name)
        if entry.path is not None:
            raw = entry.path.read_bytes()
            # A file the user saved in another encoding still shows (its error is on the entry);
            # its line ends read as text mode reads them, and the hash is of the bytes on disk.
            text = raw.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
            return text, entry, _hash(raw)
        return builtin_text(name), entry, None

    # ---- changing -----------------------------------------------------------------------

    def save(self, name: str, content: str, *, seen: str | None) -> Path:
        """Write the user's file, only if it is still what the user saw (``seen``: its hash,
        None when there was none). Checked to load first."""
        parse(name, content)
        path = self._path(name)
        private_dir(self.folder)
        fd, tmp = tempfile.mkstemp(dir=self.folder, prefix=f".{name}.", suffix=".md")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content if content.endswith("\n") else content + "\n")
        # Checked once the words are ready, right before they replace the file: an editor's save
        # that landed meanwhile is kept (a replace is atomic; another app can't share a lock).
        if digest(path) != seen:
            Path(tmp).unlink()
            msg = f"the playbook {name} changed after you saw it; nothing was saved"
            raise PlaybookError(msg)
        Path(tmp).replace(path)
        log.info("playbook.saved", extra={"playbook": name})
        return path

    def delete(self, name: str, *, seen: str | None = None) -> Entry:
        """Delete the user's file; given ``seen`` (the hash they were shown), only if it is still
        that file."""
        entry = self._entry(name)
        if entry.path is None:
            msg = f"{name} is one of Enzo's built-in playbooks: it cannot be deleted"
            raise PlaybookError(msg)
        if seen is None:
            entry.path.unlink()
        else:
            # Moved aside first (one atomic step), then checked: an editor's save that lands
            # meanwhile is a new file, never the one deleted. A changed file goes back.
            aside = entry.path.with_name(f".{name}.{time.time_ns()}.deleting")
            entry.path.rename(aside)
            try:
                changed = digest(aside) != seen
            except OSError:
                _put_back(aside, entry.path)
                msg = f"the playbook {name} could not be read; nothing was deleted"
                raise PlaybookError(msg) from None
            if changed:
                _put_back(aside, entry.path)
                msg = f"the playbook {name} changed after you saw it; nothing was deleted"
                raise PlaybookError(msg)
            aside.unlink()
        log.info("playbook.deleted", extra={"playbook": name})
        return entry

    def editable(self, name: str) -> Path:
        """The user's file for ``name``, made from the built-in one first if there is none."""
        entry = self._entry(name)
        if entry.path is not None:
            return entry.path
        return self.save(name, builtin_text(name), seen=None)

    def refresh(self, registry: ToolRegistry) -> bool:
        """Offer the playbooks as they are now (a file added, edited or deleted by hand). True
        when ``use_skill`` changed. Cheap: one folder listing when nothing changed."""
        stamp = tuple((p.name, p.stat().st_mtime_ns) for p in self._files())
        if stamp == self._stamp:
            return False
        self._stamp = stamp
        (use_skill,) = skill_tools(self.skills())
        registry.swap(use_skill)
        return True

    # ---- helpers ------------------------------------------------------------------------

    def _files(self) -> list[Path]:
        if not self.folder.is_dir():
            return []
        return sorted(
            p
            for p in self.folder.iterdir()
            if p.suffix == ".md" and p.is_file() and _NAME.match(p.stem)
        )

    def _path(self, name: str) -> Path:
        if not _NAME.match(name):
            msg = f"{name}: a playbook's name is lowercase words joined by -"
            raise PlaybookError(msg)
        return self.folder / f"{name}.md"

    def _entry(self, name: str) -> Entry:
        for e in self.entries():
            if e.name == name:
                return e
        msg = f"there is no playbook called {name}"
        raise PlaybookError(msg)


def builtin_text(name: str) -> str:
    return (resources.files("enzo.skills") / "playbooks" / f"{name}.md").read_text(encoding="utf-8")


def _put_back(aside: Path, path: Path) -> None:
    """A playbook moved aside for a delete that did not happen, back under its name, never over
    a file saved there meanwhile (then both stay, and the error says where)."""
    try:
        os.link(aside, path)
    except FileExistsError:
        msg = f"{path.stem} was saved again meanwhile; the earlier version is kept at {aside}"
        raise PlaybookError(msg) from None
    except OSError:  # a disk without hard links: a rename, only while nothing is there
        if path.exists():
            msg = f"{path.stem} was saved again meanwhile; the earlier version is kept at {aside}"
            raise PlaybookError(msg) from None
        aside.rename(path)
        return
    aside.unlink()


def digest(path: Path) -> str | None:
    return _hash(path.read_bytes()) if path.is_file() else None


def _hash(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()[:24]


class SaveParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(
        pattern=r"^[a-z][a-z0-9-]{1,40}$",
        description="The playbook's name: lowercase words joined by -, e.g. weekly-inbox-digest. "
        "An existing name changes that playbook.",
    )
    content: str = Field(
        min_length=1,
        max_length=MAX_PLAYBOOK_CHARS,
        description=(
            "The whole file: 'title: …' and 'when: …' lines, a '---' line, then '## Steps' "
            "(numbered), '## Check before saying it is done' and '## Present'."
        ),
    )
    #: Pinned before asking: the user's file as it was shown (its hash; None: there was none).
    seen: SkipJsonSchema[str | None] = None


class Saved(BaseModel):
    name: str
    location: str


def playbook_tools(playbooks: Playbooks, registry: ToolRegistry) -> list[Tool[Any, Any]]:
    """``save_playbook``: always asks, with the exact file and what changes (ADR 0050)."""

    async def prepare(args: SaveParams) -> Prepared[SaveParams]:
        try:
            skill = parse(args.name, args.content)
        except SkillError as exc:
            raise PlaybookError(str(exc)) from exc
        path = playbooks.folder / f"{args.name}.md"
        try:
            before, entry, seen = playbooks.text(args.name)
        except PlaybookError:
            before, entry, seen = None, None, None
        if entry is None:
            summary = f"Save a new playbook “{skill.title}”"
        elif entry.source == "built-in":
            summary = f"Save your own version of the playbook “{skill.title}”"
        else:
            summary = f"Change your playbook “{skill.title}”"
        diff = "".join(
            difflib.unified_diff(
                (before or "").splitlines(keepends=True),
                args.content.splitlines(keepends=True),
                fromfile=f"{args.name}.md" if before is not None else "/dev/null",
                tofile=shown(path),
            )
        )
        return Prepared(
            args.model_copy(update={"seen": seen}),
            summary=plain_words(summary, 200),
            detail=diff,
        )

    @tool(
        name="save_playbook",
        description=(
            "Save a playbook for the user, or change one: the steps for a kind of task they ask "
            "for again and again, so it goes the same way each time. Only offer it when a note "
            "says the user repeats this ask, or they corrected how you followed a playbook. "
            "The user approves the exact file on a card."
        ),
        requires_approval=True,
        always_asks="it changes your playbooks",
        summary=lambda a: plain_words(f"Save the playbook {a.name}", 200),
        activity=lambda a: plain_words(f"Saving the playbook {a.name}"),
        prepare=prepare,
    )
    async def save_playbook(args: SaveParams) -> Saved:
        path = playbooks.save(args.name, args.content, seen=args.seen)
        playbooks.refresh(registry)
        return Saved(name=args.name, location=shown(path))

    return [save_playbook]
