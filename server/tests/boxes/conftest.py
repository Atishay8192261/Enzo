"""A home folder of the test's own, with keys in it, an Enzo folder, and Enzo's own folders."""

from collections.abc import Callable, Coroutine
from pathlib import Path
from typing import Any

import pytest

from enzo.boxes.manager import Boxes, Space
from enzo.tools import shell
from enzo.tools.shell import CommandResult


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    (home / "Enzo").mkdir(parents=True)
    (home / ".ssh").mkdir()
    (home / ".ssh" / "id_test").write_text("FAKE-KEY\n")
    (home / "Documents").mkdir()
    (home / "Documents" / "diary.txt").write_text("DIARY\n")
    (home / ".config" / "enzo").mkdir(parents=True)
    (home / ".config" / "enzo" / "vault.key").write_text("VAULT\n")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("ENZO_STATE_DIR", raising=False)
    monkeypatch.delenv("ENZO_DATA_DIR", raising=False)
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    return home


@pytest.fixture
def boxes(home: Path) -> Boxes:
    return Boxes(private=(home / ".config" / "enzo",))


type Run = Callable[..., Coroutine[Any, Any, CommandResult]]


@pytest.fixture
def run(home: Path, boxes: Boxes) -> Run:
    """Runs a command in the Enzo folder, as ``run_command`` does after the yes."""

    async def go(command: str, **more: Any) -> CommandResult:
        folder = home / "Enzo"
        return await shell.run(command, folder, 20, Space(boxes, folder, own_words=True, **more))

    return go
