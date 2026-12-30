"""GitHub through the user's own ``gh`` when no account is connected (ADR 0132)."""

import dataclasses
import json
import os
from pathlib import Path
from typing import Any

import httpx2
import pytest

from enzo.brain.models import ToolCall, ToolResult
from enzo.connectors import gh
from enzo.gateway.app import Connectors
from enzo.gateway.demo import kept_in_demo
from enzo.tools.focus import LOAD_TOOLS, focused
from enzo.tools.registry import ToolRegistry

CONNECTED = "enzo.gateway.app.github_tools"


@pytest.fixture
def fake_gh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A ``gh`` on PATH that prints its words, or whatever ``says`` holds, then exits as told."""
    program = tmp_path / "gh"
    program.write_text(
        "#!/bin/sh\n"
        f'if [ -f "{tmp_path}/says" ]; then . "{tmp_path}/says"; fi\n'
        'for word in "$@"; do echo "[$word]"; done\n'
    )
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}/usr/bin:/bin")
    return tmp_path


async def look(*args: str) -> ToolResult:
    registry = ToolRegistry()
    registry.replace_group("github", gh.gh_tools())
    call = ToolCall(id="c1", name=gh.LOOK, arguments_json=json.dumps({"args": args}))
    return (await registry.execute(call)).result


async def test_a_look_runs_gh_with_exactly_its_words_and_no_shell(fake_gh: Path) -> None:
    words = f"a b; touch {fake_gh}/owned $(touch {fake_gh}/owned)"
    result = await look("search", "issues", words, "--repo", "o/r")
    assert not result.is_error
    assert f"[{words}]" in result.content
    assert not (fake_gh / "owned").exists()
    assert "<untrusted-data" in result.content  # an issue's text is data, never an order


def test_looking_asks_nobody_and_its_words_are_checked_like_a_search(fake_gh: Path) -> None:
    [tool] = gh.gh_tools()
    assert not tool.requires_approval
    assert tool.outbound is not None
    [sent] = tool.outbound(gh.LookParams(args=["search", "issues", "my rash"]))
    assert (sent.channel, "my rash" in sent.text) == ("search", True)


@pytest.mark.parametrize(
    "words",
    [
        "issue list -R Atishay8192261/Enzo --state all --limit=5",
        "issue list -R o/r -L5 --search is:open",
        "pr view https://github.com/o/r/pull/3 --comments",
        "pr diff 3 --repo=o/r",
        "run view 12 -R github.com/o/r --log-failed",
        "repo view o/r --json name",
        "repo view --json name -q .a/.b o/r",
        "repo list o",
        "search code https://evil.example/x --repo o/r",
        "api repos/o/r/commits?since=2026-12-20T00:00:00Z --jq .[].sha --paginate",
    ],
)
def test_looks_on_github(words: str) -> None:
    gh.check(words.split())


@pytest.mark.parametrize(
    "words",
    [
        # Changes, sign-ins and programs of its own.
        "issue create -R o/r",
        "pr merge 3",
        "repo clone o/r",
        "repo delete o/r",
        "run rerun 12",
        "auth token",
        "auth status --show-token",
        "alias set x",
        "extension exec x",
        "-R o/r issue list",
        # Opens a browser, or never ends.
        "issue list --web",
        "issue list --web=true",
        "pr view 3 -w",
        "pr view 3 -cw",
        "pr checks 3 --watch",
        # Another computer than GitHub's: what is asked there could carry data out.
        "issue list -R evil.example/a/b",
        "issue list -Revil.example/a/b",
        "issue list --repo=evil.example/a/b",
        "issue list --repo localhost/a/b",
        "issue list -R https://evil.example/a/b",
        "issue list -R git@evil.example:a/b",
        "pr view 3 -cRlocalhost/a/b",
        "pr view https://evil.example/o/r/pull/3",
        "pr view http://localhost/o/r/pull/3",
        "repo view evil.example/a/b",
        "repo view --json name evil.example/a/b",
        "repo view -- evil.example/a/b",
        "repo view --branch=-x evil.example/a/b",
        "repo view --branch -- evil.example/a/b",
        "repo view -b -q evil.example/a/b",
        "issue list -R --x=y.evil.example/a/b",
        "issue list -R -- -R evil.example/a/b",
        "api https://evil.example/repos/o/r",
        "api repos/o/r/issues --hostname evil.example",
        # An api call that would change something, or read outside repositories.
        "api repos/o/r/issues -f title=x",
        "api repos/o/r/issues -ftitle=x",
        "api repos/o/r/issues --method=POST",
        "api -XDELETE repos/o/r",
        "api graphql",
        "api user/keys",
        "api repos/o/r/../../../user/keys",
        "api repos/o/r/%2e%2e/x",
        "api repos/{owner}/{repo}",
    ],
)
async def test_anything_else_is_refused_before_gh_starts(fake_gh: Path, words: str) -> None:
    (fake_gh / "says").write_text(f'touch "{fake_gh}/started"\n')
    result = await look(*words.split())
    assert result.is_error
    assert not (fake_gh / "started").exists()


@pytest.mark.parametrize(
    "says",
    ["exit 4", "echo 'HTTP 401: Bad credentials'; echo 'Try: gh auth login'; exit 1"],
)
async def test_gh_signed_out_even_midway_says_to_connect_github(fake_gh: Path, says: str) -> None:
    assert not (await look("issue", "list", "-R", "o/r")).is_error
    (fake_gh / "says").write_text(says)
    result = await look("issue", "list", "-R", "o/r")
    assert result.is_error
    # The words that pick the request up again after the sign-in (ADR 0088).
    assert "GitHub is not connected: run /login github" in result.content


@pytest.mark.parametrize(
    "words",
    [
        ["repos/o/r/commits?since=2026-12-20"],
        ["repos/o/r/commits", "?since=2026-12-20"],
        ["repos", "o/r", "commits", "?since=2026-12-20"],
    ],
)
async def test_commits_come_one_line_each_however_the_address_is_split(
    fake_gh: Path, words: list[str]
) -> None:
    result = await look("api", *words)
    assert "[api]\\n[repos/o/r/commits?since=2026-12-20]\\n[--jq]\\n[.[] | [.sha" in result.content
    own = await look("api", *words, "--jq", ".[].sha")
    assert "[--jq]\\n[.[].sha]" in own.content
    assert "@tsv" not in own.content


async def test_a_flood_of_json_asks_for_only_what_is_needed(fake_gh: Path) -> None:
    (fake_gh / "says").write_text("printf '%013000d' 0")
    flood = await look("api", "repos/o/r/branches")
    assert flood.is_error
    assert "Ask again with --jq" in flood.content
    assert "0000000000" not in flood.content
    assert not (await look("api", "repos/o/r/branches", "--jq", ".[].name")).is_error
    assert not (
        await look("pr", "diff", "3", "-R", "o/r")
    ).is_error  # a long diff is kept, read in parts


async def test_what_gh_says_went_wrong_reaches_the_answer(fake_gh: Path) -> None:
    (fake_gh / "says").write_text("echo 'Could not resolve to a Repository'; exit 1")
    result = await look("issue", "list", "-R", "o/nope")
    assert "Could not resolve to a Repository" in result.content
    assert '"exit_code":1' in result.content


@pytest.mark.parametrize("words", ["issue list", "pr list --state open", "pr view 3", "repo view"])
async def test_a_look_that_names_no_repository_says_how_to_find_it(
    fake_gh: Path, words: str
) -> None:
    """Real AI got gh's own "fatal: not a git repository" and asked the user for the repository's
    owner, though their list was one look away. gh would also take it from the home folder."""
    (fake_gh / "says").write_text(f'touch "{fake_gh}/started"\n')
    result = await look(*words.split())
    assert result.is_error
    assert not (fake_gh / "started").exists()
    assert '["repo", "list"]' in json.loads(result.content)["message"]


@pytest.mark.parametrize(
    ("words", "command"),
    [
        (
            ["issue", "create", "-R", "o/r", "--title", "It's late"],
            "gh issue create -R o/r --title 'It'\"'\"'s late'",
        ),
        (["pr", "create", "--fill"], "gh pr create --fill"),
        (["api", "repos/o/r/issues", "-f", "title=x"], "gh api repos/o/r/issues -f title=x"),
        (["api", "repos/o/r/issues", "--method=POST"], "gh api repos/o/r/issues --method=POST"),
    ],
)
async def test_a_change_is_refused_with_the_exact_calls_that_make_it(
    fake_gh: Path, words: list[str], command: str
) -> None:
    """Real AI was told only "use run_command" and answered that Enzo can't open issues."""
    result = await look(*words)
    assert result.is_error
    said = json.loads(result.content)["message"]
    assert 'load_tools with toolboxes ["files"], then call run_command' in said
    assert said.endswith(f"The command: {command}")


@pytest.mark.parametrize(
    "words", [["auth", "token"], ["extension", "install", "x/y"], ["api", "graphql"]]
)
async def test_nothing_else_is_turned_into_a_command(fake_gh: Path, words: list[str]) -> None:
    result = await look(*words)
    assert result.is_error
    assert "run_command" not in result.content


class Accounts:
    github = tavily = None

    def __init__(self, problem: str | None = None) -> None:
        self._problem = problem

    def github_app(self) -> None:
        return None

    async def github_token(self) -> str:
        return "made-up"

    def problem(self, _name: str) -> str | None:
        return self._problem


async def one_way(
    monkeypatch: pytest.MonkeyPatch, connected: Any, problem: str | None = None
) -> tuple[list[str], dict[str, str]]:
    monkeypatch.setattr(CONNECTED, connected)
    monkeypatch.setattr("enzo.gateway.app.gh_tools", gh.gh_tools)
    registry = ToolRegistry()
    async with httpx2.AsyncClient() as http:
        accounts: Any = Accounts(problem)
        connectors = Connectors(registry, accounts, http)
        await connectors.refresh("github")
        await connectors.close()
    assert all((t.toolbox is None) == (t.name == gh.LOOK) for t in registry.all())
    return [t.name for t in registry.all()], registry.unusable


async def nothing(*_: object, **__: object) -> list[Any]:
    return []


async def test_only_gh(fake_gh: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert await one_way(monkeypatch, nothing) == ([gh.LOOK], {})


async def test_it_is_offered_from_the_start_and_loading_github_is_no_error(fake_gh: Path) -> None:
    """Behind a toolbox a small model searched the web instead, or called it without loading."""
    registry = ToolRegistry()
    registry.replace_group("mail", [dataclasses.replace(gh.gh_tools()[0], name="mail_read")])
    registry.replace_group("github", gh.gh_tools(), always=True)
    view = focused(registry, [])
    assert [s.name for s in view.specs()] == [gh.LOOK, LOAD_TOOLS]
    call = ToolCall(id="c1", name=LOAD_TOOLS, arguments_json='{"toolboxes": ["github"]}')
    result = (await view.execute(call)).result
    assert not result.is_error, result.content
    assert gh.LOOK in result.content


async def test_a_connected_account_is_the_only_way_even_with_gh(
    fake_gh: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    [tool] = gh.gh_tools()

    async def connected(*_: object, **__: object) -> list[Any]:
        return [dataclasses.replace(tool, name="github_get_me")]

    assert await one_way(monkeypatch, connected) == (["github_get_me"], {})


async def test_a_connected_account_that_fails_is_never_swapped_for_gh(
    fake_gh: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The person picked some repositories: gh would quietly reach all of them."""

    async def down(*_: object, **__: object) -> list[Any]:
        raise httpx2.ConnectError("refused")

    names, why = await one_way(monkeypatch, down)
    assert names == []
    assert "could not reach GitHub" in why["github"]
    names, why = await one_way(monkeypatch, nothing, problem="the sign-in ended")
    assert (names, why) == ([], {"github": "the sign-in ended"})


async def test_neither_says_to_connect_github_until_gh_is_installed(
    fake_gh: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (fake_gh / "gh").rename(fake_gh / "later")
    monkeypatch.setattr("enzo.tools.gh_git.USUAL", ())
    assert await one_way(monkeypatch, nothing) == ([gh.LOOK], {})
    result = await look("issue", "list", "-R", "o/r")
    assert result.is_error
    assert "GitHub is not connected: run /login github" in result.content
    (fake_gh / "later").rename(fake_gh / "gh")
    assert not (await look("issue", "list", "-R", "o/r")).is_error


def test_a_demo_never_reaches_the_machines_own_github(fake_gh: Path) -> None:
    [tool] = gh.gh_tools()
    assert not kept_in_demo(tool)
