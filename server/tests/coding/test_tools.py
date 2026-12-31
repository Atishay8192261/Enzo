"""The code steps on a real git repository (ADR 0041)."""

import asyncio
import json
import stat
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest

from enzo.brain.models import ToolCall
from enzo.coding import ProjectChanges, Projects, code_tools, search
from enzo.coding.projects import secret_file
from enzo.coding.tools import pushes
from enzo.store.repository import Store
from enzo.tools.registry import Tool, ToolRegistry


def sh(root: Path, *args: str) -> str:
    return subprocess.run(  # noqa: S603 - the test's own commands
        args, cwd=root, check=True, capture_output=True, text=True
    ).stdout


@pytest.fixture
def repo(home_tmp: Path) -> Path:
    root = home_tmp / "calc"
    (root / "src").mkdir(parents=True)
    (root / "src" / "calc.py").write_text("def add(a, b):\n    return a - b\n")
    (root / "test_calc.py").write_text(
        "from src.calc import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n"
    )
    (root / ".env").write_text("TOKEN=abc\n")
    (root / ".gitignore").write_text("build/\n")
    (root / "build").mkdir()
    (root / "build" / "out.py").write_text("return a - b\n")
    sh(root, "git", "init", "-q", "-b", "main")
    sh(root, "git", "config", "user.email", "t@example.com")
    sh(root, "git", "config", "user.name", "Test")
    sh(root, "git", "add", "src", "test_calc.py", ".gitignore")
    sh(root, "git", "commit", "-q", "-m", "first")
    return root


@pytest.fixture
async def tools(store: Store, repo: Path) -> dict[str, Tool[Any, Any]]:
    projects = Projects(store.engine)
    await projects.grant(str(repo))
    return {t.name: t for t in code_tools(projects, changes=ProjectChanges(repo.parent / "undo"))}


async def run(t: Tool[Any, Any], **args: object) -> Any:
    """Prepare (as the loop does before asking) then run."""
    params = t.params.model_validate(args)
    if t.prepare is not None:
        params = (await t.prepare(params)).args
    return await t.handler(params)


async def prepared(t: Tool[Any, Any], **args: object) -> Any:
    assert t.prepare is not None
    return await t.prepare(t.params.model_validate(args))


@pytest.mark.parametrize("with_rg", [True, False])
async def test_find_and_search_skip_ignored_files_git_and_secrets(
    tools: dict[str, Tool[Any, Any]], repo: Path, with_rg: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    if not with_rg:
        monkeypatch.setattr("enzo.coding.tools.ripgrep", lambda: None)
    elif not __import__("shutil").which("rg"):
        pytest.skip("ripgrep is not installed")
    projects_tools = (
        tools
        if with_rg
        else {
            t.name: t
            for t in code_tools(_projects(tools), changes=ProjectChanges(repo.parent / "undo"))
        }
    )
    found = await run(projects_tools["find_code_files"], project="calc", pattern="*.py")
    assert found.files == ["src/calc.py", "test_calc.py"]
    deep = await run(projects_tools["find_code_files"], project="calc", pattern="src/**/*.py")
    assert deep.files == ["src/calc.py"]
    hits = await run(projects_tools["search_code"], project="calc", pattern=r"return a\s-")
    assert [(m.path, m.line) for m in hits.matches] == [("src/calc.py", 2)]
    # .env holds a secret: a search never returns its lines.
    secret = await run(projects_tools["search_code"], project="calc", pattern="TOKEN")
    assert secret.matches == []


def _projects(tools: dict[str, Tool[Any, Any]]) -> Projects:
    """The Projects the fixture's tools close over (to remake the tools with patched search)."""
    handler = tools["list_projects"].handler
    cell = next(c for c in handler.__closure__ or () if isinstance(c.cell_contents, Projects))
    return cell.cell_contents  # type: ignore[no-any-return]


async def test_search_never_follows_a_link_out_of_the_project(
    tools: dict[str, Tool[Any, Any]], repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (repo.parent / "diary.txt").write_text("return a - b, my secret\n")
    (repo / "notes.txt").symlink_to(repo.parent / "diary.txt")
    for rg in (True, False):
        if not rg:
            monkeypatch.setattr("enzo.coding.tools.ripgrep", lambda: None)
        made = {
            t.name: t
            for t in code_tools(_projects(tools), changes=ProjectChanges(repo.parent / "undo"))
        }
        hits = await run(made["search_code"], project="calc", pattern="secret")
        assert hits.matches == [], rg
        found = await run(made["find_code_files"], project="calc", pattern="*.txt")
        assert found.files == [], rg


async def test_a_folder_swapped_for_a_link_while_writing_is_refused(
    tools: dict[str, Tool[Any, Any]], repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    outside = repo.parent / "elsewhere"
    outside.mkdir()
    real_mkdir = Path.mkdir

    def swapped(self: Path, *args: Any, **kwargs: Any) -> None:
        real_mkdir(self, *args, **kwargs)
        if self == repo / "new":  # someone replaces the new folder with a link out
            self.rmdir()
            self.symlink_to(outside)

    p = await prepared(tools["write_code_file"], project="calc", path="new/x.py", content="x\n")
    monkeypatch.setattr(Path, "mkdir", swapped)
    with pytest.raises(Exception, match="not inside"):
        await tools["write_code_file"].handler(p.args)
    assert not (outside / "x.py").exists()


async def test_a_bad_regex_is_an_error_for_the_brain(
    tools: dict[str, Tool[Any, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = ToolRegistry(tools.values())
    call = ToolCall(
        id="c1", name="search_code", arguments_json=json.dumps({"project": "calc", "pattern": "("})
    )
    out = await registry.execute(call)
    assert out.status == "failed"


async def test_read_gives_numbered_lines_and_a_range(tools: dict[str, Tool[Any, Any]]) -> None:
    text = await run(tools["read_code"], project="calc", path="test_calc.py", start_line=4, lines=2)
    assert text.text == "4\tdef test_add():\n5\t    assert add(2, 3) == 5"
    assert (text.start_line, text.end_line, text.total_lines) == (4, 5, 5)


async def test_reading_a_secret_file_asks_first(tools: dict[str, Tool[Any, Any]]) -> None:
    p = await prepared(tools["read_code"], project="calc", path=".env")
    assert p.ask
    assert "passwords or keys" in (p.summary or "")
    plain = await prepared(tools["read_code"], project="calc", path="src/calc.py")
    assert not plain.ask
    assert secret_file(".env.local")
    assert secret_file("id_ed25519")
    assert secret_file("prod.pem")
    assert not secret_file(".env.example")
    assert not secret_file("environment.py")


async def test_a_path_outside_the_project_is_refused(
    tools: dict[str, Tool[Any, Any]], repo: Path
) -> None:
    (repo.parent / "outside.txt").write_text("secret")
    registry = ToolRegistry(tools.values())
    for name, args in [
        ("read_code", {"project": "calc", "path": "../outside.txt"}),
        ("read_code", {"project": "calc", "path": ".git/config"}),
        ("find_code_files", {"project": "calc", "pattern": "*", "folder": ".."}),
        ("read_code", {"project": "elsewhere", "path": "x.py"}),
    ]:
        out = await registry.execute(ToolCall(id=name, name=name, arguments_json=json.dumps(args)))
        assert out.status == "failed", (name, args)
        assert "secret" not in out.result.content


async def test_an_edit_shows_its_exact_diff_and_writes_only_what_was_shown(
    tools: dict[str, Tool[Any, Any]], repo: Path
) -> None:
    edit = tools["edit_code"]
    assert edit.requires_approval
    args = {"project": "calc", "path": "src/calc.py", "old_text": "a - b", "new_text": "a + b"}
    p = await prepared(edit, **args)
    assert p.detail.splitlines() == [
        "--- a/src/calc.py",
        "+++ b/src/calc.py",
        "@@ -1,2 +1,2 @@",
        " def add(a, b):",
        "-    return a - b",
        "+    return a + b",
    ]
    assert p.summary == "Change src/calc.py in calc"
    # The file changes after the user saw the card: nothing is written.
    path = repo / "src" / "calc.py"
    path.write_text("def add(a, b):\n    return a - b  # changed\n")
    with pytest.raises(Exception, match="changed after the user saw"):
        await edit.handler(p.args)
    assert path.read_text().endswith("# changed\n")
    path.write_text("def add(a, b):\n    return a - b\n")
    done = await edit.handler((await prepared(edit, **args)).args)
    assert (done.lines_added, done.lines_removed) == (1, 1)
    assert path.read_text() == "def add(a, b):\n    return a + b\n"


async def test_an_edit_that_matches_twice_or_not_at_all_is_refused(
    tools: dict[str, Tool[Any, Any]],
) -> None:
    with pytest.raises(Exception, match="appears 3 times"):
        await prepared(
            tools["edit_code"], project="calc", path="src/calc.py", old_text="a", new_text="x"
        )
    with pytest.raises(Exception, match="does not appear"):
        await prepared(
            tools["edit_code"], project="calc", path="src/calc.py", old_text="zz", new_text="x"
        )


async def test_an_edit_keeps_the_file_s_mode(tools: dict[str, Tool[Any, Any]], repo: Path) -> None:
    script = repo / "run.sh"
    script.write_text("echo hi\n")
    script.chmod(0o755)
    await run(tools["edit_code"], project="calc", path="run.sh", old_text="hi", new_text="bye")
    assert script.stat().st_mode & 0o777 == 0o755


@pytest.mark.parametrize("special", [stat.S_ISUID, stat.S_ISGID, stat.S_ISVTX])
async def test_changed_code_never_keeps_a_special_permission(
    tools: dict[str, Tool[Any, Any]], repo: Path, special: int
) -> None:
    """A program that runs as its owner must not do so with words Enzo wrote."""
    script = repo / "run.sh"
    script.write_text("echo hi\n")
    script.chmod(0o755 | special)
    assert stat.S_IMODE(script.stat().st_mode) == 0o755 | special
    await run(tools["edit_code"], project="calc", path="run.sh", old_text="hi", new_text="bye")
    assert stat.S_IMODE(script.stat().st_mode) == 0o755


async def test_writing_a_new_file_shows_it_whole_and_refuses_a_link_out(
    tools: dict[str, Tool[Any, Any]], repo: Path
) -> None:
    p = await prepared(
        tools["write_code_file"], project="calc", path="src/new.py", content="x = 1\n"
    )
    assert p.summary == "Create src/new.py in calc"
    assert "--- /dev/null" in p.detail
    assert "+x = 1" in p.detail
    await tools["write_code_file"].handler(p.args)
    assert (repo / "src" / "new.py").read_text() == "x = 1\n"
    (repo / "out").symlink_to(repo.parent)
    with pytest.raises(Exception, match="not inside"):
        await prepared(tools["write_code_file"], project="calc", path="out/evil.py", content="x")
    assert not (repo.parent / "evil.py").exists()


async def test_escape_codes_in_a_file_never_reach_the_card(
    tools: dict[str, Tool[Any, Any]], repo: Path
) -> None:
    (repo / "bad.txt").write_text("title \x1b]0;pwned\x07 here\n")
    p = await prepared(
        tools["edit_code"], project="calc", path="bad.txt", old_text="here", new_text="there"
    )
    assert "\x1b" not in p.detail
    assert "\x07" not in p.detail


async def test_a_command_asks_with_its_exact_text_and_runs_in_the_project(
    tools: dict[str, Tool[Any, Any]], repo: Path
) -> None:
    t = tools["run_in_project"]
    assert t.requires_approval
    assert t.summary is not None
    params = t.params.model_validate({"project": "calc", "command": "pwd && ls src"})
    assert t.summary(params) == "Run this command in calc: pwd && ls src"
    out = await run(t, project="calc", command="pwd && ls src")
    assert out.output.splitlines() == [str(repo), "calc.py"]
    assert out.exit_code == 0


@pytest.mark.parametrize(
    "command",
    [
        "git push",
        "git push --force origin main",
        "cd x && git push -f",
        "git -C . push origin HEAD",
        "/usr/bin/git push",
        "echo hi;git push",
        "true&&git push origin",
    ],
)
async def test_pushing_is_never_run(tools: dict[str, Tool[Any, Any]], command: str) -> None:
    assert pushes(command)
    with pytest.raises(Exception, match="does not push"):
        await prepared(tools["run_in_project"], project="calc", command=command)


async def test_a_refused_push_names_the_exact_calls_that_make_it(
    tools: dict[str, Tool[Any, Any]], repo: Path
) -> None:
    with pytest.raises(Exception, match="does not push") as refused:
        await prepared(tools["run_in_project"], project="calc", command="git push", folder="src")
    said = str(refused.value)
    assert 'load_tools with toolboxes ["files"], then call run_command' in said
    assert said.endswith(f"The command: cd {repo / 'src'} && git push")


def test_other_git_commands_are_not_pushes() -> None:
    assert not pushes("git status")
    assert not pushes("echo push")
    assert not pushes("pnpm test")


async def test_stopping_a_command_kills_what_it_started(
    tools: dict[str, Tool[Any, Any]], repo: Path
) -> None:
    marker = repo / "late.txt"
    task = asyncio.create_task(
        run(tools["run_in_project"], project="calc", command="(sleep 2; touch late.txt) & sleep 30")
    )
    await asyncio.sleep(0.5)
    task.cancel()
    started = time.monotonic()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert time.monotonic() - started < 5
    await asyncio.sleep(2.5)
    assert not marker.exists()


async def test_git_status_diff_and_log(tools: dict[str, Tool[Any, Any]], repo: Path) -> None:
    (repo / "src" / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    status = await run(tools["git_status"], project="calc")
    assert "## main" in status.output
    assert " M src/calc.py" in status.output
    diff = await run(tools["git_diff"], project="calc")
    assert "+    return a + b" in diff.output
    log = await run(tools["git_log"], project="calc")
    assert log.output.strip().endswith("Test first")


async def test_git_never_runs_the_repository_s_fsmonitor(
    tools: dict[str, Tool[Any, Any]], repo: Path
) -> None:
    hook = repo.parent / "ran.txt"
    sh(repo, "git", "config", "core.fsmonitor", f"touch {hook}; false")
    await run(tools["git_status"], project="calc")
    assert not hook.exists()


async def test_a_commit_shows_message_files_and_diff_and_commits_only_those(
    tools: dict[str, Tool[Any, Any]], repo: Path
) -> None:
    (repo / "src" / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    (repo / "notes.md").write_text("draft\n")  # changed too, not part of this commit
    (repo / "test_calc.py").write_text("# also changed, not part of this commit\n")
    (repo / "test_more.py").write_text("x = 1\n")
    commit = tools["git_commit"]
    assert commit.requires_approval
    args = {"project": "calc", "message": "fix add", "files": ["src/calc.py", "test_more.py"]}
    p = await prepared(commit, **args)
    assert p.summary == "Commit 2 files in calc: “fix add”"
    assert p.detail.startswith("Message:\nfix add\n\nFiles:\n")
    assert " M src/calc.py" in p.detail
    assert "?? test_more.py" in p.detail
    assert "+    return a + b" in p.detail
    assert "+x = 1" in p.detail
    # Changed after the card: refused.
    (repo / "test_more.py").write_text("x = 2\n")
    with pytest.raises(Exception, match="changed after the user saw"):
        await commit.handler(p.args)
    done = await run(commit, **args)
    assert done.files == ["src/calc.py", "test_more.py"]
    assert sh(repo, "git", "log", "-1", "--format=%s").strip() == "fix add"
    assert sh(repo, "git", "status", "--short").rstrip() == " M test_calc.py\n?? .env\n?? notes.md"


async def test_nothing_to_commit_is_said(tools: dict[str, Tool[Any, Any]]) -> None:
    with pytest.raises(Exception, match="no changes"):
        await prepared(tools["git_commit"], project="calc", message="x", files=["src/calc.py"])


async def test_grant_card_names_the_exact_folder_and_revoke_ends_access(
    store: Store, repo: Path, tmp_path: Path
) -> None:
    projects = Projects(store.engine)
    tools = {t.name: t for t in code_tools(projects, changes=ProjectChanges(tmp_path / "undo"))}
    link = tmp_path / "shortcut"
    link.symlink_to(repo)
    p = await prepared(tools["grant_project"], folder=str(link))
    assert p.args.folder == str(repo)
    assert tools["grant_project"].summary is not None
    assert str(repo) in p.detail
    assert "a git repository" in p.detail
    await tools["grant_project"].handler(p.args)
    listed = await run(tools["list_projects"])
    assert [x.name for x in listed.projects] == ["calc"]
    await run(tools["revoke_project"], project="calc")
    with pytest.raises(Exception, match="not a project Enzo may work in"):
        await run(tools["read_code"], project="calc", path="src/calc.py")
    (tmp_path / ".x").mkdir()
    with pytest.raises(Exception, match="hidden"):
        await prepared(tools["grant_project"], folder=str(tmp_path / ".x"))


async def test_the_search_programs_never_see_enzos_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ripgrep and git run with plain settings only, like a shell command."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "key-secret-value")
    monkeypatch.setenv("LANG", "C.UTF-8")
    code, out, _err = await search._run("env", cwd=tmp_path)
    assert code == 0
    assert "secret-value" not in out
    assert "LANG=C.UTF-8" in out


async def test_the_project_list_says_github_is_elsewhere(tools: dict[str, Any]) -> None:
    """Asked what is open on a GitHub repository, real AI looked here and asked for a folder."""
    listed = await run(tools["list_projects"])
    assert "GitHub" in listed.note
