"""A granted notes folder is read-only (ADR 0077, spec §6.3, §12.4): search can read it, but no
tool that writes, edits or deletes a file, or runs a command in a folder, can reach into it."""

import json
import os
import re
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from enzo.brain.models import ToolCall
from enzo.coding import ProjectChanges, Projects, code_tools
from enzo.notes import Notes
from enzo.store.repository import Store
from enzo.tools.files import file_tools
from enzo.tools.registry import ToolRegistry
from enzo.tools.shell import shell_tools

NOTE = "Prefers aisle seats.\n"
REFUSED = r"not inside the workspace|leads outside the workspace|not a project Enzo may work in"


def shown(path: Path) -> str:
    return "~/" + path.relative_to(Path.home()).as_posix()


def relative(path: Path, start: Path) -> str:
    return os.path.relpath(path, start)


def names(folder: Path) -> list[str]:
    return [p.name for p in folder.iterdir()]


@pytest.fixture
def notes_folder() -> Iterator[Path]:
    with tempfile.TemporaryDirectory(dir=Path.home(), prefix="enzo-notes-ro-") as folder:
        yield Path(folder).resolve()


async def test_a_notes_folder_grant_gives_no_tool_a_way_to_write_into_it(
    store: Store, notes_folder: Path, tmp_path: Path
) -> None:
    note = notes_folder / "Travel.md"
    note.write_text(NOTE)
    await Notes(store.engine).grant(str(notes_folder))
    root = tmp_path / "Enzo"
    root.mkdir()
    (root / "door").symlink_to(notes_folder, target_is_directory=True)
    registry = ToolRegistry(
        [
            *file_tools(root),
            *shell_tools(root),
            *code_tools(Projects(store.engine), changes=ProjectChanges(tmp_path / "undo")),
        ]
    )
    # The same note, as each kind of path a tool might be handed.
    ways = [str(note), shown(note), relative(note, root), "door/Travel.md"]
    attempts: list[tuple[str, dict[str, object]]] = []
    for way in ways:
        attempts += [
            ("create_file", {"path": way + ".new", "content": "x"}),
            ("edit_file", {"path": way, "old_text": "aisle", "new_text": "window"}),
            ("delete_file", {"path": way}),
            ("edit_code", {"project": way, "path": "Travel.md", "old_text": "a", "new_text": "b"}),
            ("write_code_file", {"project": way, "path": "New.md", "content": "x"}),
        ]
    for folder in [str(notes_folder), relative(notes_folder, root), "door"]:
        attempts.append(
            ("run_command", {"command": "touch ran.md; rm Travel.md", "folder": folder})
        )
    for name, args in attempts:
        done = await registry.execute(
            ToolCall(id=name, name=name, arguments_json=json.dumps(args)), approved=True
        )
        assert done.status == "failed", (name, args)
        # Refused on purpose, in the tool's own words, not by a crash further in.
        assert re.search(REFUSED, done.result.content), (name, args, done.result.content)
    assert note.read_text() == NOTE
    assert names(notes_folder) == ["Travel.md"]
