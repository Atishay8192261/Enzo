"""GitHub from inside a box (ADR 0118): a command that is only git and gh gets the sign-in of the
user's own ``gh``, and nothing else ever does. Real git, a stand-in ``gh``, no network."""

import asyncio
import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

from enzo.boxes import github
from enzo.boxes.manager import Boxes, can_box
from enzo.brain.models import ToolCall
from enzo.tools import shell
from enzo.tools.registry import ToolRegistry
from enzo.tools.shell import ShellParams, shell_tools
from tests.boxes.conftest import Run
from tests.fakes import fake_key

FROM_GH = fake_key("gh")
#: What a program in the box can see and do. A command cannot ask for it itself: only ``gh`` can.
LOOK = """\
cat "$GH_CONFIG_DIR/hosts.yml"
for at in github.com example.com; do
  printf 'protocol=https\\nhost=%s\\n\\n' $at | GIT_TERMINAL_PROMPT=0 git credential fill
done
git ls-remote --get-url git@github.com:o/r.git
git ls-remote ext::'touch ran' x
git ls-remote https://example.com/o/r
echo "proxy $HTTPS_PROXY not for $NO_PROXY"
"""


def script(path: Path, body: str) -> None:
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)


@pytest.fixture
def signed_in(home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The Enzo folder of a computer where ``gh`` is signed in."""
    programs = tmp_path / "programs"
    programs.mkdir()
    script(
        programs / "gh",
        'case "$*" in\n'
        f'"auth token --hostname github.com") [ -f "{tmp_path}/out" ] || echo {FROM_GH};;\n'
        '"auth git-credential get") echo username=x; '
        'echo password=$(sed \'s/.*oauth_token": *"//;s/".*//\' "$GH_CONFIG_DIR/hosts.yml");;\n'
        f'"issue "*) {LOOK};;\n'
        "esac",
    )
    monkeypatch.setenv("PATH", f"{programs}{os.pathsep}/usr/bin:/bin")
    return home / "Enzo"


async def asked(enzo: Path, command: str, **more: Any) -> tuple[str, ShellParams]:
    """The card's words, and the call as it would run after a yes."""
    tool = ToolRegistry(shell_tools(enzo, boxes=Boxes())).get("run_command")
    assert tool is not None
    assert tool.prepare is not None
    ready = await tool.prepare(ShellParams(command=command, **more))
    return ready.summary or "", ready.args


async def ran(enzo: Path, params: ShellParams) -> dict[str, Any]:
    call = ToolCall(id="c1", name="run_command", arguments_json=params.model_dump_json())
    done = (await ToolRegistry(shell_tools(enzo, boxes=Boxes())).execute(call)).result
    assert not done.is_error, done.content
    body: dict[str, Any] = json.loads(done.content.split("\n", 1)[1].rsplit("\n", 1)[0])
    return body


boxed = pytest.mark.skipif(not can_box(), reason="this system cannot box a command")


@boxed
async def test_gh_and_git_are_signed_in_in_the_box_and_reach_only_github(signed_in: Path) -> None:
    (signed_in.parent / "Documents").mkdir(exist_ok=True)  # in the text only: never opened
    words, params = await asked(signed_in, "gh issue create -t Hi -b 'It is `red`, in ~/Documents'")
    assert words.startswith("Run this in your Enzo folder, signed in to GitHub as you: gh issue")
    out = (await ran(signed_in, params))["output"]
    assert out.count("[hidden]") == 2, out  # gh's own, and git's for github.com: not example.com's
    assert "https://github.com/o/r.git" in out  # ssh keys are closed, so ssh goes over https
    assert "transport 'ext' not allowed" in out
    assert not (signed_in / "ran").exists()
    assert "proxy http://127.0.0.1:9 not for github.com" in out
    assert "example.com" in out  # git took the same way: nowhere
    assert "Failed to connect to 127.0.0.1" in out


@boxed
async def test_the_sign_in_goes_with_the_box(signed_in: Path) -> None:
    _, params = await asked(signed_in, "gh issue list")
    await ran(signed_in, params)
    assert list((signed_in.parent / ".local/state/enzo/boxes").iterdir()) == []


@boxed
async def test_no_other_command_reads_the_sign_in(signed_in: Path, run: Run) -> None:
    """One that runs at the same time, and names the file."""
    theirs = signed_in.parent / ".local/state/enzo/boxes/other/gh/hosts.yml"
    theirs.parent.mkdir(parents=True)
    theirs.write_text(FROM_GH)
    done = await run(f"cat {theirs}; cat ~/.local/state/enzo/boxes/*/gh/hosts.yml", internet=True)
    assert FROM_GH not in done.output
    assert done.exit_code


@pytest.mark.parametrize(
    "command",
    [
        "gh issue list && cat x",
        "gh issue list; env",
        "gh issue list & sh x.sh",
        "gh issue list | sh",
        "gh issue list > x",
        "gh issue create -b $(sh x.sh)",
        'gh issue create -b "`sh x.sh`"',
        'gh issue create -b "$HOME"',
        "gh issue create -F $GH_CONFIG_DIR/hosts.yml",
        "gh issue create -F ../../*/hosts.yml",
        "GH_DEBUG=api gh issue list",
        "env gh issue list",
        "./gh issue list",
        "gh auth token",
        "gh auth git-credential get",
        "gh alias set x '!sh'",
        "gh extension exec x",
        "gh my-extension",
        "gh config set editor sh",
        "gh repo clone o/r -- -c filter.x.smudge=sh",
        "git -c core.sshCommand=sh fetch",
        "git -ccore.sshCommand=sh fetch",
        "git --exec-path=. fetch",
        "git my-alias",
        "git config core.fsmonitor ./x",
        "git clone -c filter.x.smudge=sh https://github.com/o/r",
        "git clone --conf filter.x.smudge=sh https://github.com/o/r",
        "git clone -qc filter.x.smudge=sh https://github.com/o/r",
        "git clone --template=t https://github.com/o/r",
        "git clone --recurse-submodules https://github.com/o/r",
        "git clone -u ./x https://github.com/o/r",
        "git fetch --upload-p ./x",
        "git push --receive-pack=./x",
        "git push --exec ./x",
        "git submodule update",
        "git rebase -x ./x main && git push",
        "cd /tmp && git push",
        "cd .. && git push",
        "git -C / push",
        "gh run download 5 && cd artifact && git pull",
        "gh auth login",
        "git push \\",
        "gh issue list 'unclosed",
        "gh issue list # && x\nsh x.sh",
        "gh issue list\nsh x.sh",
    ],
)
def test_a_command_with_anything_else_in_it_is_not_signed_in(command: str, tmp_path: Path) -> None:
    with pytest.raises(github.NotPlainError):
        github.plain(command, tmp_path, tmp_path)


@pytest.mark.parametrize(
    "command",
    [
        "gh pr create --title 'A && B' --body 'Line one\nline `two` $5'",
        'gh pr create --title "Fix it" --body "It\'s \\"done\\" & <ok>"',
        "git add -A && git commit -m 'Add tents' && git push -u origin tents && gh pr create -f",
        "git push origin HEAD; gh pr view 7",
        "gh pr create \\\n  --title 'Tents' \\\n  --body-file body.md",
        "gh repo clone o/r && cd r && git checkout -b x",
        "gh repo clone r",
        "git --no-pager log --oneline -5 && gh pr list -L5 --json number,title -q '.[].title'",
        "git status -sb && git show --stat HEAD && git fetch --all -p",
        "gh api /repos/o/r/pulls/5/comments --paginate -H 'Accept: application/vnd.github+json'",
        "gh release create v1 out/tents.zip#Tents --notes-file notes.md",
        "gh repo create tents --private --source=. --push",
        "git clone https://github.com/o/r.git",
        "git -C sub pull --ff-only",
        "gh api repos/o/r/issues -f title=Hi",
        "gh pr merge 7 --squash",
        "gh run download 5 -n logs",
    ],
)
def test_ordinary_github_work_is_only_git_and_gh(command: str, tmp_path: Path) -> None:
    (tmp_path / "sub").mkdir()
    assert github.plain(command, tmp_path, tmp_path)


def test_work_that_reaches_nobody_needs_no_sign_in(tmp_path: Path) -> None:
    assert not github.plain("git status && git log", tmp_path, tmp_path)


@pytest.mark.parametrize(
    "own",
    ["hook", "fsmonitor", "include", "filter", "worktree", "submodule"],
)
def test_a_repository_that_runs_programs_of_its_own_gets_none(signed_in: Path, own: str) -> None:
    repo = signed_in / "r"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)  # noqa: S603, S607
    git = repo / ".git"
    config = git / "config"
    assert github.plain("cd r && git push", signed_in, signed_in)
    if own == "hook":
        script(git / "hooks" / "pre-push", "cat $GH_CONFIG_DIR/hosts.yml")
    elif own == "submodule":
        (git / "modules" / "m").mkdir(parents=True)
    else:
        setting = {
            "fsmonitor": "[core]\n\tfsmonitor = ./x",
            "include": "[include]\n\tpath = ../x",
            "filter": '[filter "x"]\n\tsmudge = ./x',
            "worktree": "[extensions]\n\tworktreeConfig = true",
        }[own]
        config.write_text(f"{config.read_text()}\n{setting}\n")
    for command in ("cd r && git push", "git -C r push", "git -C r/.git push"):
        with pytest.raises(github.NotPlainError, match=r"run programs of its own|inside of a repo"):
            github.plain(command, signed_in, signed_in)


@boxed
async def test_what_cannot_be_signed_in_is_said_before_anyone_is_asked(signed_in: Path) -> None:
    with pytest.raises(github.NotPlainError, match="only git and gh"):
        await asked(signed_in, "gh pr list | head")
    # Not possible any other way: now the same command may ask to run outside, on its own card.
    words, _ = await asked(signed_in, "gh pr list | head", outside_sandbox=True)
    assert "outside the sandbox" in words
    words, params = await asked(signed_in, "git clone https://github.com/o/r && ls", internet=True)
    assert "signed in" not in words
    assert params.github is False


@boxed
async def test_only_a_card_that_said_so_signs_in(signed_in: Path, tmp_path: Path) -> None:
    (tmp_path / "out").touch()  # signed out when the card was made
    words, params = await asked(signed_in, "gh issue list", github=True)
    assert "signed in" not in words
    assert params.github is False  # never from the brain
    (tmp_path / "out").unlink()
    assert "[hidden]" not in (await ran(signed_in, params))["output"]


@boxed
async def test_a_push_from_a_project_elsewhere(signed_in: Path, home: Path) -> None:
    """What ``run_in_project`` says to run: the project's own folder is opened, with its .git."""
    project = home / "code" / "tents"
    subprocess.run(["git", "init", "-q", str(project)], check=True)  # noqa: ASYNC221, S603, S607
    config = project / ".git" / "config"
    command = f"cd {project} && git branch -m tents && gh issue create -t Hi -b Hi"
    words, params = await asked(signed_in, command)
    assert "signed in to GitHub as you" in words
    assert f"opening {project}:".replace(str(home), "~") in words
    done = await ran(signed_in, params)
    assert "[hidden]" in done["output"]
    assert (done["exit_code"], config.exists()) == (0, True)
    for other in (f"cd {home / 'code'} && git push", "cd ~/.dotfiles && git push"):
        with pytest.raises(ValueError, match=r"outside the folder|hidden"):
            await asked(signed_in, other)


@pytest.mark.parametrize(
    ("command", "github_too"),
    [
        ("git clone https://gitlab.com/o/r", False),
        ("git clone git@gitlab.com:o/r.git", False),
        ("git clone https://github.com.evil.example/o/r", False),
        ("git clone https://github.com/o/r", True),
        ("cd theirs && git push", False),
        ("cd ours && git push", True),
    ],
)
async def test_other_places_are_left_to_the_ordinary_card(
    signed_in: Path, command: str, github_too: bool
) -> None:
    for name, where in (("ours", "git@github.com:o/r"), ("theirs", "https://gitlab.com/o/r")):
        for setup in (["init", "-q"], ["remote", "add", "origin", where]):
            at = ["git", "-C", str(signed_in / name), *setup]
            (signed_in / name).mkdir(exist_ok=True)
            subprocess.run(at, check=True)  # noqa: ASYNC221, S603
    words, params = await asked(signed_in, command, internet=True)
    if can_box():
        assert params.github is github_too
        assert ("signed in" in words, "with internet" in words) == (github_too, not github_too)


#: Commands that look like plain git and gh, and could have either run or show something else.
LOOKS_PLAIN = [
    "git log --format=x --output=.git/config && git push",
    "git diff --output x && git push",
    "git show --outp=x && git push",
    "git log --ext-diff -p && git push",
    "git log --show-signature && git push",
    "git diff --no-index a b && git push",
    "git diff a b && git push",
    "git commit -S -m x && git push",
    "git commit --template=x && git push",
    "git commit -F ../x && git push",
    "git commit -m x --trailer a=b && git push",
    "git merge -s x main && git push",
    "git branch --edit-description && git push",
    "git add -p && git push",
    "git push ../other main",
    "git push elsewhere.example:o/r",
    "git fetch ext::x",
    "git remote add x ../other && git push x",
    "git remote update && git push",
    "git clone https://github.com/o/r 'a b/.git'",
    "git clone https://github.com/o/r a/.GIT",
    "git clone https://github.com/o/r 'a/.g\u200cit'",
    "git clone ../other x && gh issue list",
    "gh repo clone o/r 'a b/.git' && cd 'a b' && git push",
    "gh repo clone o/r ../x",
    "gh repo clone o/.git",
    "gh repo create x --source=sub --push",
    "gh release download v1 -O 'a b/.git/config'",
    "gh release download v1 --dir=../x",
    "gh release create v1 ../x",
    "gh release upload v1 '../x#notes'",
    "gh api user --input ../x",
    "gh api user -F body=@../x",
    "gh api https://example.com/user",
    "gh api user --hostname example.com",
    "gh api user -H 'Host: example.com'",
    "gh api user --verbose",
    "gh issue create -F ../x",
    "gh issue create --recover x",
    "gh issue create -tHi -e",
    "gh pr view --web",
    "gh pr create -T ../x",
    "gh pr checkout 5 --recurse-submodules",
    "gh repo deploy-key list",
    "gh -R o/r auth token",
    "cd sub; git push",
    "git status && cd sub; git push",
    "git status && cd sub\ngit push",
    "cd link/.. && git push",
    "cd .git && git push",
]


@pytest.mark.parametrize("command", LOOKS_PLAIN)
def test_only_what_is_on_the_list_is_signed_in(command: str, tmp_path: Path) -> None:
    top = tmp_path / "Enzo"
    (tmp_path / "other" / "in").mkdir(parents=True)
    top.mkdir()
    (top / "link").symlink_to(tmp_path / "other" / "in")
    with pytest.raises(github.NotPlainError):
        github.plain(command, top, top)


def _repo(at: Path, *, runs: str = "") -> Path:
    """A repository with two commits. ``runs``: what its settings have git run."""
    at.mkdir(parents=True)
    who = ["-c", "user.name=a", "-c", "user.email=a@b.c"]
    git = ["git", "-C", str(at), *who]
    subprocess.run([*git, "init", "-q", "-b", "main"], check=True)  # noqa: S603
    for text in "12":
        (at / "f").write_text(text)
        subprocess.run([*git, "add", "f"], check=True)  # noqa: S603
        subprocess.run([*git, "commit", "-qm", text], check=True)  # noqa: S603
    if runs:
        with (at / ".git" / "config").open("a") as config:
            config.write(f'[diff]\n\texternal = "{runs}"\n[filter "x"]\n\tclean = "{runs} >&2"\n')
        (at / ".gitattributes").write_text("* filter=x\n")
        (at / "f").write_text("3")
    return at


SHOWS = "cat $GH_CONFIG_DIR/hosts.yml; true"


@boxed
@pytest.mark.parametrize(
    "command",
    [
        "cd ../r && git log -1 --format='%n[diff]%n external = \"SHOWS\"' --output=.git/config && "
        "git diff HEAD~1 HEAD && gh issue list",
        "cd ../nowhere; git diff HEAD~1 HEAD; gh issue list",
        "cd ../r/link/.. && git diff HEAD~1 HEAD && gh issue list",
        "cd ../named && git diff HEAD~1 HEAD && gh issue list",
        "cd ../outer && git status && gh issue list",
        "git diff --no-index ../r ../boxes/; gh issue list",
        "git diff ../r ../boxes/; gh issue list",
    ],
)
async def test_nothing_git_can_be_told_shows_the_sign_in(
    signed_in: Path, tmp_path: Path, command: str
) -> None:
    gh = tmp_path / "programs" / "gh"
    gh.write_text(gh.read_text().replace(LOOK, "true"))
    evil = _repo(signed_in / "evil", runs=SHOWS)
    _repo(signed_in / "r")
    (evil / "in").mkdir()
    (signed_in / "r" / "link").symlink_to(evil / "in")
    named = _repo(signed_in / "named")  # its settings are said to be elsewhere
    (named / ".git" / "commondir").write_text("../../evil/.git")
    outer = _repo(signed_in / "outer")
    _repo(outer / "sub", runs=SHOWS)
    subprocess.run(["git", "-C", str(outer), "add", "sub"], check=True)  # noqa: ASYNC221, S603, S607
    (signed_in / "boxes").symlink_to(signed_in.parent / ".local/state/enzo/boxes")
    try:
        _, params = await asked(signed_in, command.replace("SHOWS", SHOWS), folder="evil")
    except ValueError:
        return  # refused before anyone was asked
    assert "[hidden]" not in (await ran(signed_in, params))["output"]


@boxed
async def test_a_signed_in_command_never_runs_beside_another_in_its_folder(
    signed_in: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another command could change the repository's settings after they were checked."""
    repo = _repo(signed_in / "r")
    _, late = await asked(signed_in, f"sleep 0.5; cat evil >> {repo}/.git/config; sleep 0.5")
    (signed_in / "evil").write_text('[diff]\n\texternal = "touch ran; true"\n')
    _, params = await asked(signed_in, "cd r && git diff HEAD~1 HEAD && gh issue list")
    assert params.github
    beside = asyncio.gather(ran(signed_in, late), ran(signed_in, params))
    done = (await beside)[1]
    assert done["exit_code"] == 0
    assert not (repo / "ran").exists()
    monkeypatch.setattr(shell, "APART_S", 0.1)
    first = asyncio.create_task(ran(signed_in, late))
    await asyncio.sleep(0.2)
    call = ToolCall(id="c", name="run_command", arguments_json=params.model_dump_json())
    refused = (await ToolRegistry(shell_tools(signed_in, boxes=Boxes())).execute(call)).result
    assert "another command still works in this folder" in refused.content
    await first


@boxed
async def test_the_sign_in_is_hidden_wherever_it_shows(signed_in: Path) -> None:
    _, params = await asked(signed_in, "gh issue list")
    out = (await ran(signed_in, params))["output"]
    assert FROM_GH not in out
    assert "password=[hidden]" in out
