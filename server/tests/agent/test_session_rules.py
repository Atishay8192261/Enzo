"""Session rules in the loop (ADR 0049): risky commands and private details always ask."""

import json
from collections.abc import Sequence
from pathlib import Path

import pytest

from enzo.agent.loop import ApprovalNeeded, SessionApproved
from enzo.brain import Message, ToolCall
from enzo.brain.fake import ScriptedBrain
from enzo.privacy.check import Verdict
from enzo.tools import ToolRegistry
from enzo.tools.registry import AlwaysAsks, Outgoing, SessionRule
from enzo.tools.risky import always_asks, risk
from enzo.tools.shell import command_rule, shell_tools
from tests.agent.test_loop import run

RISKY = [
    "rm notes.txt",
    "/bin/rm -rf build",
    "git push",
    "git push origin main",
    "git -C repo push",
    "git merge feature",
    "git pull",
    "gh pr merge 12",
    "find . -name '*.tmp' -delete",
    "sh -c 'rm -rf x'",
    "pytest && git push",
    "echo hi | mail bob@example.com",
    "curl -X POST https://example.com",
    "npm publish",
    "sudo ls",
    "make clean",
    "git reset --hard",
    "`rm x`",
    "echo $(rm x)",
]
SAFE = [
    "pytest",
    "uv run pytest -q tests/test_calc.py",
    "git status",
    "git diff",
    "ls -la $HOME",
    "python -m calc 2 3",
    "npm test",
    "wc -l notes.md",
]


@pytest.mark.parametrize("command", RISKY)
def test_risky_commands_always_ask(command: str) -> None:
    assert always_asks(command)
    assert command_rule(command, Path("/work")) == AlwaysAsks(risk(command) or "")
    assert risk(command) in {
        "deletes",
        "sends something",
        "pushes",
        "merges",
        "publishes",
        "runs as another user",
    }


@pytest.mark.parametrize("command", SAFE)
def test_other_commands_can_be_approved_for_the_session(command: str) -> None:
    assert not always_asks(command)
    rule = command_rule(command, Path("/work"))
    assert isinstance(rule, SessionRule)
    assert rule.words == f"{command} in /work"
    # The exact text in the exact folder: another folder or another command is another kind.
    other = command_rule(command, Path("/elsewhere"))
    assert isinstance(other, SessionRule)
    assert other.key != rule.key
    changed = command_rule(command + " -x", Path("/work"))
    assert isinstance(changed, SessionRule)
    assert changed.key != rule.key


class Flags:
    """A privacy check that finds a private detail in everything sent."""

    async def check(self, outgoing: Sequence[Outgoing], history: Sequence[Message]) -> Verdict:
        return Verdict(lines=("This includes a health detail",), kinds=("a health detail",))


def call(cid: str, command: str) -> ToolCall:
    return ToolCall(id=cid, name="run_command", arguments_json=json.dumps({"command": command}))


async def test_a_session_rule_lets_the_same_command_through(tmp_path: Path) -> None:
    registry = ToolRegistry(shell_tools(tmp_path))
    rule = command_rule("echo hi", tmp_path)
    assert isinstance(rule, SessionRule)
    brain = ScriptedBrain(
        [Message.assistant(tool_calls=(call("a", "echo hi"),)), Message.assistant("ok")]
    )
    events, out = await run(brain, registry, granted={rule.key})
    assert out.stop == "final_answer"
    assert [type(e) for e in events if isinstance(e, (SessionApproved, ApprovalNeeded))] == [
        SessionApproved
    ]


async def test_what_the_privacy_check_flags_always_asks(tmp_path: Path) -> None:
    registry = ToolRegistry(shell_tools(tmp_path))
    rule = command_rule("echo hi", tmp_path)
    assert isinstance(rule, SessionRule)
    brain = ScriptedBrain([Message.assistant(tool_calls=(call("b", "echo hi"),))])
    events, out = await run(brain, registry, granted={rule.key}, privacy=Flags())
    assert out.stop == "approval_pending"
    (request,) = out.pending
    assert request.session is None  # the card offers no "for this session"
    assert not [e for e in events if isinstance(e, SessionApproved)]
