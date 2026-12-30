"""One yes for one job: what a command plainly needs is on its first card (ADR 0118)."""

from pathlib import Path

import pytest

from enzo.boxes import needs
from enzo.boxes.manager import Boxes, can_box
from enzo.context import conversation_var
from enzo.tools.files import FileToolError
from enzo.tools.registry import ToolRegistry
from enzo.tools.shell import ShellParams, shell_tools


@pytest.mark.parametrize(
    "command",
    [
        "python3 -m venv .venv && .venv/bin/pip install -q cowsay",
        "npm install left-pad",
        "npm --silent install",
        "pnpm i",
        "uv add httpx",
        "uv pip install httpx",
        "python -m pip install x",
        "curl -sSfLo a.pdf https://example.com/a.pdf",
        "cd site && git pull",
        "git -C site push",
        "npx prettier --check .",
        "PIP_NO_INPUT=1 pip install x",
        "go mod download",
        "curl http://localhost:80 && curl https://example.com",
    ],
)
def test_a_command_that_gets_something_has_the_internet(command: str) -> None:
    assert needs.internet(command)


@pytest.mark.parametrize(
    "command",
    [
        "ls -la",
        "python3 tents.py",
        "echo 'pip install x' > readme.md",
        "grep -r curl .",
        "npm test",
        "uv run pytest",
        "git commit -m 'Fetch, pull and push'",
        "cat install.txt",
        "curl -s http://localhost:8000/a",
        "sort add.txt",
    ],
)
def test_an_ordinary_command_gets_nothing_more(command: str) -> None:
    assert not needs.internet(command)
    assert needs.never_boxed(command) is None


@pytest.mark.parametrize(
    ("command", "wanted"),
    [
        ("python3 -m http.server 8000 & curl -s localhost:8000", True),
        ("psql -c 'select 1'", True),
        ("python3 tents.py", False),
        ("echo localhost", False),
    ],
)
def test_a_program_on_this_computer(command: str, wanted: bool) -> None:
    assert needs.this_computer(command) is wanted


@pytest.mark.parametrize(
    ("command", "program"),
    [
        ("docker ps", "docker"),
        ("cd site && sudo make install", "sudo"),
        ("brew install tents", "brew"),
        ("brew --version", None),
        ("open chart.png", "open"),
        ("python3 open.py", None),
        ("cat docker", None),
    ],
)
def test_what_no_box_can_run(command: str, program: str | None) -> None:
    assert needs.never_boxed(command) == program


@pytest.mark.skipif(not can_box(), reason="this system cannot box a command")
async def test_the_first_card_says_it(home: Path) -> None:
    conversation_var.set("one-yes")
    tool = ToolRegistry(shell_tools(home / "Enzo", boxes=Boxes())).get("run_command")
    assert tool is not None
    assert tool.prepare is not None
    ready = await tool.prepare(ShellParams(command="pip install cowsay"))
    assert ready.summary == (
        "Run this in your Enzo folder, with internet (it could send files out): pip install cowsay"
    )
    # Sure to fail inside: said at once, and only then may it ask to run outside.
    outside = ShellParams(command="docker ps", outside_sandbox=True)
    with pytest.raises(FileToolError, match="in the sandbox first"):
        await tool.prepare(outside)
    with pytest.raises(FileToolError, match="does not work in the sandbox"):
        await tool.prepare(ShellParams(command="docker ps"))
    assert "outside the sandbox" in ((await tool.prepare(outside)).summary or "")
