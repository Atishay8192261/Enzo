"""A home folder of the test's own, with keys in it, an Enzo folder, and Enzo's own folders."""

from pathlib import Path

import pytest

from enzo.boxes.manager import Boxes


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
