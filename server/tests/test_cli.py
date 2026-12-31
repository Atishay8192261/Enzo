"""`enzo` opens a new chat; `enzo -c` / `enzo --continue` the last one (#57)."""

import contextlib
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest

from enzo import __version__, backup, cli, updates


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[list[str]]:
    """What `enzo` would run, with the download, the gateway and the app faked."""
    runs: list[list[str]] = []
    app = tmp_path / "enzo-tui"

    @contextlib.contextmanager
    def gateway(dep: object = None) -> Iterator[SimpleNamespace]:
        runs.append(["gateway", getattr(dep, "destination", "local")])
        yield SimpleNamespace(url="http://127.0.0.1:8787", token=None)

    def call(argv: list[str], **_kwargs: object) -> int:
        runs.append(argv)
        return 0

    monkeypatch.setattr("enzo.cli.tui.ensure", lambda *_a, **_k: app)
    monkeypatch.setattr("enzo.cli._gateway", gateway)
    monkeypatch.setattr("enzo.cli.subprocess.call", call)
    return runs


@pytest.mark.parametrize(
    ("argv", "flags"),
    [
        ([], []),
        (["chat"], []),
        (["-c"], ["--continue"]),
        (["--continue"], ["--continue"]),
        (["chat", "--continue"], ["--continue"]),
        (["chat", "-c"], ["--continue"]),
        (["setup"], ["--setup"]),  # the guided setup again (ADR 0048)
    ],
)
def test_a_new_chat_unless_asked_to_continue(
    started: list[list[str]], argv: list[str], flags: list[str]
) -> None:
    assert cli.main(argv) == 0
    where, run = started
    assert where == ["gateway", "local"]
    assert run[1:] == flags
    assert run[0].endswith("enzo-tui")


def test_once_deployed_enzo_opens_the_always_on_one_and_local_opens_this_computers(
    started: list[list[str]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from enzo.deploy import record  # noqa: PLC0415

    monkeypatch.setenv("ENZO_CONFIG_DIR", str(tmp_path / "config"))
    dep = record.Deployment(
        "me@box",
        8789,
        "/home/me/.local/bin/enzo",
        "Linux",
        "x86_64",
        __version__,
        "2026-11-27T00:00:00+00:00",
    )
    record.save(tmp_path / "config", dep)
    assert (tmp_path / "config" / "deploy.json").stat().st_mode & 0o777 == 0o600
    assert cli.main([]) == 0
    assert cli.main(["--local"]) == 0
    assert cli.main(["connect", "box", "-c"]) == 0
    gateways = [r for r in started if r[0] == "gateway"]
    assert gateways == [["gateway", "me@box"], ["gateway", "local"], ["gateway", "me@box"]]
    assert started[-1][1:] == ["--continue"]
    assert cli.main(["--remote", "elsewhere"]) == 1  # not where Enzo is deployed: said, not guessed


@pytest.mark.parametrize("argv", [["connect"], ["--remote", "box"], ["connect", "box"]])
def test_connect_with_nothing_deployed_says_so_before_fetching_the_terminal_app(
    argv: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("ENZO_CONFIG_DIR", str(tmp_path / "config"))  # nothing deployed
    fetched: list[object] = []
    monkeypatch.setattr("enzo.cli.tui.ensure", lambda *a, **_k: fetched.append(a))
    assert cli.main(argv) == 1
    assert "Enzo isn't deployed anywhere from this computer yet" in capsys.readouterr().err
    assert fetched == []  # no download of the terminal app just to say that


@pytest.fixture
def uv_tool(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, bool]]:
    """Enzo installed as a uv tool, PyPI's newest 9.9.9, the install itself faked."""
    runs: list[tuple[str, bool]] = []
    monkeypatch.setattr("enzo.updates.programs.find", lambda _name: "/home/u/.local/bin/uv")
    monkeypatch.setattr("enzo.updates.sys.prefix", "/home/u/.local/share/uv/tools/enzo-agent")
    monkeypatch.setattr("enzo.rosetta.under_rosetta", lambda: False)
    monkeypatch.setattr("enzo.updates.newest_release", lambda _http: "9.9.9")

    def upgrade(version: str, *, move_to_arm64: bool = False) -> updates.Upgraded:
        runs.append((version, move_to_arm64))
        return updates.Upgraded(ok=True, version=version, output="")

    monkeypatch.setattr("enzo.updates.upgrade", upgrade)
    return runs


def test_update_when_already_the_latest_says_so(
    uv_tool: list[tuple[str, bool]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """#56: uv said "Nothing to upgrade", then Enzo said "Updated."."""
    monkeypatch.setattr("enzo.updates.newest_release", lambda _http: __version__)
    assert cli.main(["update"]) == 0
    assert uv_tool == []
    assert capsys.readouterr().out == f"Enzo {__version__} is already the latest.\n"


def test_update_installs_the_newest_release_checked_by_hash(
    uv_tool: list[tuple[str, bool]], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["update"]) == 0
    assert uv_tool == [("9.9.9", False)]
    out = capsys.readouterr().out
    assert "Downloading Enzo 9.9.9 and checking every file against the SHA-256 it pins" in out
    assert f"Updated Enzo {__version__} → 9.9.9. " in out


def test_under_rosetta_update_moves_to_a_native_python(
    uv_tool: list[tuple[str, bool]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr("enzo.rosetta.under_rosetta", lambda: True)
    monkeypatch.setattr("enzo.updates.newest_release", lambda _http: __version__)
    assert cli.main(["update"]) == 0
    assert uv_tool == [(__version__, True)]
    assert f"Enzo {__version__} now runs on your Mac's own Python." in capsys.readouterr().out


def test_a_failed_update_claims_nothing(
    uv_tool: list[tuple[str, bool]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        "enzo.updates.upgrade",
        lambda _v, **_: updates.Upgraded(ok=False, version=__version__, output="Hash mismatch"),
    )
    assert cli.main(["update"]) == 2
    said = capsys.readouterr()
    assert "Updated" not in said.out
    assert "Hash mismatch" in said.err


def test_update_without_pypi_says_so(
    uv_tool: list[tuple[str, bool]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr("enzo.updates.newest_release", lambda _http: None)
    assert cli.main(["update"]) == 1
    assert uv_tool == []
    assert "could not ask PyPI" in capsys.readouterr().out


def test_the_version_on_disk_is_read_fresh() -> None:
    assert updates.installed_version() == __version__  # this checkout, installed editable


def test_a_mistyped_command_names_the_one_it_could_be(capsys: pytest.CaptureFixture[str]) -> None:
    """It was a list of all twenty commands, some of them Enzo's own."""
    with pytest.raises(SystemExit) as stopped:
        cli.main(["doctr"])
    assert stopped.value.code == 2
    assert capsys.readouterr().err == (
        "✗ There is no command 'doctr'. Did you mean: enzo doctor? See them all with: enzo --help\n"
    )


def test_help_says_what_a_command_does_and_lists_only_the_users(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit):
        cli.main(["doctor", "--help"])
    assert "Check this installation and say how to fix problems." in capsys.readouterr().out
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    listed = capsys.readouterr().out
    assert "    doctor  " in listed
    assert "    demo  " not in listed  # the hosted demo's own, for its machine


def test_restoring_a_file_that_is_not_there_says_so_first(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """It asked to stop Enzo, and only then said there was no such file."""
    monkeypatch.setattr("enzo.backup.launcher.health", lambda _port: object())
    folders = backup.Folders(workspace=tmp_path, data=tmp_path, config=tmp_path)
    with pytest.raises(backup.BackupError, match="There is no file at"):
        backup.restore(tmp_path / "gone.tar.gz", "", folders, ports=[1])
