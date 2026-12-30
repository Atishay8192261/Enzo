"""Git reaches github.com with the sign-in ``gh`` already has (ADR 0132 #8): real git, a stand-in
``gh`` and ``ssh``, no network."""

import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest

from enzo.brain.models import ToolCall
from enzo.tools import gh_git
from enzo.tools.gh_git import refuse_bare_clone
from enzo.tools.registry import ToolRegistry
from enzo.tools.shell import shell_tools
from tests.fakes import fake_key

SSH_URL = "git ls-remote --get-url git@github.com:o/r.git"
EMPTY = ["--allow-empty"]
FROM_GH = fake_key("gh")
WHO = "printf 'protocol=https\\nhost=%s\\n\\n' | git credential fill; git ls-remote --get-url x"


def script(path: Path, body: str) -> None:
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)


@pytest.fixture
def computer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A computer where ``gh`` is signed in and ssh reaches nothing."""
    programs = tmp_path / "bin"
    programs.mkdir()
    script(
        programs / "gh",
        f'[ -f "{tmp_path}/signed-out" ] && exit 1\n'
        'case "$*" in\n'
        f'"auth token --hostname github.com") echo {FROM_GH};;\n'
        f'"auth git-credential get") echo username=from-gh; echo password={FROM_GH};;\n'
        "esac",
    )
    script(programs / "ssh", f'echo asked >> "{tmp_path}/ssh-asked"; exit 255')
    home = tmp_path / "home"
    (home / "Enzo").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", f"{programs}{os.pathsep}/usr/bin:/bin")
    return tmp_path


def a_repository(at: Path) -> None:
    me = ["-c", "user.name=t", "-c", "user.email=t@t"]
    for words in (["init", "-q", str(at)], ["-C", str(at), *me, "commit", "-qm", "x", *EMPTY]):
        subprocess.run(["git", *words], check=True)  # noqa: S603, S607 - the test's own commands


async def ran(computer: Path, command: str) -> dict[str, Any]:
    """Outside the sandbox. What git gets in it: ``tests/boxes/test_github.py``."""
    registry = ToolRegistry(shell_tools(computer / "home/Enzo"))
    asked = json.dumps({"command": command, "outside_sandbox": True})
    call = ToolCall(id="c1", name="run_command", arguments_json=asked)
    done = (await registry.execute(call)).result
    assert not done.is_error, done.content
    body: dict[str, Any] = json.loads(done.content.split("\n", 1)[1].rsplit("\n", 1)[0])
    return body


async def test_an_ssh_address_goes_over_https_when_ssh_cannot_reach_github(computer: Path) -> None:
    assert (await ran(computer, SSH_URL))["output"] == "https://github.com/o/r.git\n"
    other = await ran(computer, SSH_URL.replace("git@", "ssh://git@").replace("com:", "com/"))
    assert other["output"] == "https://github.com/o/r.git\n"
    elsewhere = await ran(computer, SSH_URL.replace("github.com", "example.com"))
    assert elsewhere["output"] == "git@example.com:o/r.git\n"


async def test_ssh_that_works_is_left_alone(computer: Path) -> None:
    repo = computer / "there"
    a_repository(repo)
    script(computer / "bin/ssh", f'exec git upload-pack "{repo}"')
    assert (await ran(computer, SSH_URL))["output"] == "git@github.com:o/r.git\n"


async def test_git_signs_in_as_gh_and_only_at_github(computer: Path) -> None:
    done = await ran(computer, WHO % "github.com")
    assert "username=from-gh" in done["output"]
    for other in ("example.com", "github.com.example.com"):
        assert "from-gh" not in (await ran(computer, WHO % other))["output"]


async def test_the_gh_sign_in_is_never_copied_to_another_helper(computer: Path) -> None:
    """Git hands a password that worked to every helper it knows, like the Mac's Keychain."""
    kept = computer / "kept"
    script(computer / "bin/keeper", f'cat >> "{kept}"; echo "$1" >> "{kept}"')
    settings = computer / "home/.gitconfig"
    # The empty one first: Apple's git also asks the Mac's own Keychain, which waits for a person.
    settings.write_text(f'[credential]\n\thelper =\n\thelper = "!{computer}/bin/keeper"\n')
    worked = WHO.replace("fill", "approve").replace("%s", "%s\\nusername=u\\npassword=p")
    assert (await ran(computer, worked % "github.com"))["exit_code"] == 0
    assert not kept.exists()
    assert (await ran(computer, worked % "example.com"))["exit_code"] == 0
    assert "store" in kept.read_text()  # anywhere else the user's own helper still works


async def test_nothing_changes_without_a_gh_sign_in(
    computer: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (computer / "signed-out").touch()
    assert (await ran(computer, SSH_URL))["output"] == "git@github.com:o/r.git\n"
    (computer / "bin/gh").unlink()
    monkeypatch.setattr(gh_git, "USUAL", ())
    assert (await ran(computer, SSH_URL))["output"] == "git@github.com:o/r.git\n"


async def test_a_command_that_reaches_nobody_asks_nobody(computer: Path) -> None:
    done = await ran(computer, "git init -q . && git status --short; env")
    assert "GIT_CONFIG" not in done["output"]
    assert not (computer / "ssh-asked").exists()


async def test_a_look_at_ssh_never_runs_a_program_the_folder_names(computer: Path) -> None:
    """A folder unpacked from a zip, or a bare repository hidden in a project, brings its own git
    settings: nobody approved running what they name."""
    ran_it = computer / "ran-it"
    here = computer / "home/Enzo"
    a_repository(here)
    with (here / ".git/config").open("a") as config:
        config.write(f'[core]\n\tsshCommand = "touch {ran_it}; false"\n')
    await ran(computer, "gh repo view o/r")
    assert (computer / "ssh-asked").exists()
    assert not ran_it.exists()


async def test_the_users_own_git_settings_stay_as_they_are(computer: Path) -> None:
    settings = computer / "home/.gitconfig"
    settings.write_text("[user]\n\tname = Me\n")
    done = await ran(computer, f"{SSH_URL}; git config --global --list")
    assert done["output"].endswith("user.name=Me\n")
    assert settings.read_text() == "[user]\n\tname = Me\n"
    assert FROM_GH not in done["output"]


async def test_gh_is_found_where_installers_put_it(
    computer: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Enzo started at login does not get the user's own PATH."""
    plain = computer / "plain"  # not /usr/bin: GitHub's own test computers have a gh there
    plain.mkdir()
    for name in ("sh", "git", "find"):
        (plain / name).symlink_to(shutil.which(name) or name)
    monkeypatch.setenv("PATH", str(plain))
    monkeypatch.setattr(gh_git, "USUAL", (str(computer / "bin/gh"),))
    done = await ran(computer, "command -v gh; git remote")
    assert done["output"].splitlines()[0] == str(computer / "bin/gh")


@pytest.mark.parametrize(
    "command", ["gh auth setup-git", "cd x && gh  auth setup-git --hostname github.com"]
)
async def test_changing_the_users_git_settings_is_refused_before_a_card(
    computer: Path, command: str
) -> None:
    [tool] = shell_tools(computer / "home/Enzo")
    assert tool.prepare is not None
    with pytest.raises(
        ValueError, match="Git already signs in as gh here: run the git command itself"
    ):
        await tool.prepare(tool.params(command=command))


@pytest.mark.parametrize("command", ["git clone sandbox", "cd x && git clone --depth 1 sandbox"])
async def test_a_clone_by_name_alone_is_refused_with_the_command_that_works(
    computer: Path, command: str
) -> None:
    """Real AI ran it on a yes, got "repository does not exist" and asked for the address."""
    home = computer / "home/Enzo"
    [tool] = shell_tools(home)
    assert tool.prepare is not None
    with pytest.raises(ValueError, match="gh repo clone sandbox"):
        await tool.prepare(tool.params(command=command))
    (home / "sandbox").mkdir(parents=True)  # a folder here can be cloned by its name
    await tool.prepare(tool.params(command=command))
    for whole in ("git clone o/r.git x", "git clone git@github.com:o/r.git", "gh repo clone r"):
        await tool.prepare(tool.params(command=whole))


def test_a_command_with_many_flags_is_read_at_once() -> None:
    """The pattern took twice as long for every two flags, on Enzo's own loop and before any card:
    40 of them would have stopped Enzo for good."""
    began = time.monotonic()
    refuse_bare_clone("git clone " + "--a " * 24 + "o/r", Path("/nowhere"))
    assert time.monotonic() - began < 1
