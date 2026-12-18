"""`enzo notes`: list, add and remove read-only notes folders, by number or by path."""

import contextlib
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest

from enzo import cli
from enzo.paths import shown


class Reply:
    def __init__(self, body: object) -> None:
        self.body = body

    def raise_for_status(self) -> "Reply":
        return self

    def json(self) -> object:
        return self.body


class Http:
    """The gateway's /note-folders routes, kept in a list."""

    def __init__(self, folders: list[dict[str, object]]) -> None:
        self.folders = folders
        self.deleted: list[str] = []

    def get(self, path: str) -> Reply:
        assert path == "/note-folders"
        return Reply(list(self.folders))

    def delete(self, path: str) -> Reply:
        self.deleted.append(path)
        return Reply(None)


@pytest.fixture
def http(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Http:
    fake = Http([{"id": 1, "folder": shown(tmp_path)}, {"id": 4, "folder": "~/Notes"}])

    @contextlib.contextmanager
    def gateway(_dep: object = None) -> Iterator[SimpleNamespace]:
        yield SimpleNamespace(url="http://127.0.0.1:8787", token=None)

    @contextlib.contextmanager
    def client(_gateway: object) -> Iterator[Http]:
        yield fake

    monkeypatch.setattr("enzo.cli._gateway", gateway)
    monkeypatch.setattr("enzo.cli._gateway_client", client)
    return fake


@pytest.mark.parametrize("argv", [["notes"], ["notes", "list"]])
def test_list_shows_each_folder_with_its_number(
    http: Http, tmp_path: Path, capsys: pytest.CaptureFixture[str], argv: list[str]
) -> None:
    assert cli.main(argv) == 0
    assert capsys.readouterr().out == f"1  {shown(tmp_path)}\n4  ~/Notes\n"


@pytest.mark.parametrize("given", ["4", "#4", "~/Notes"])
def test_remove_by_number_or_by_the_path_listed(
    http: Http, capsys: pytest.CaptureFixture[str], given: str
) -> None:
    assert cli.main(["notes", "remove", given]) == 0
    assert http.deleted == ["/note-folders/4"]
    assert "Enzo can no longer search ~/Notes." in capsys.readouterr().out


def test_remove_by_a_path_typed_another_way(
    http: Http, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path.parent)
    assert cli.main(["notes", "remove", f"./{tmp_path.name}/"]) == 0
    assert http.deleted == ["/note-folders/1"]


@pytest.mark.parametrize("given", ["9", "~/Elsewhere", "Notes"])
def test_remove_of_an_unknown_folder_says_so_and_deletes_nothing(
    http: Http, capsys: pytest.CaptureFixture[str], given: str
) -> None:
    assert cli.main(["notes", "remove", given]) == 1
    assert http.deleted == []
    assert capsys.readouterr().err == f"✗ No notes folder {given}. See them with: enzo notes\n"
