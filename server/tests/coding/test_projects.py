"""Which folders can be granted, and the guard that keeps every path inside a project (ADR 0041)."""

import os
from pathlib import Path

import pytest

from enzo.coding import Project, ProjectError, Projects, check_folder, inside
from enzo.paths import shown
from enzo.store.repository import Store


@pytest.fixture
def home(tmp_path: Path) -> Path:
    (tmp_path / "home" / "code" / "app").mkdir(parents=True)
    return tmp_path / "home"


def test_a_project_folder_inside_home_is_granted_as_its_real_path(home: Path) -> None:
    (home / "link").symlink_to(home / "code" / "app")
    assert check_folder(str(home / "code" / "app"), home=home) == (home / "code" / "app").resolve()
    # A link is granted as the folder it leads to, so the card names the real one.
    assert check_folder(str(home / "link"), home=home) == (home / "code" / "app").resolve()


@pytest.mark.parametrize(
    ("folder", "why"),
    [
        (".", "home folder"),
        ("..", "home folder"),
        ("/", "home folder"),
        ("Library", "~/Library"),
        ("library/Caches", "~/Library"),  # a disk that ignores case: the same folder
        (".ssh", "hidden"),
        (".config/enzo/x", "hidden"),
        ("code/.hidden", "hidden"),
    ],
)
def test_home_library_and_hidden_folders_are_never_granted(
    home: Path, folder: str, why: str
) -> None:
    target = home / folder
    target.mkdir(parents=True, exist_ok=True)
    with pytest.raises(ProjectError, match=why):
        check_folder(str(target), home=home)


def test_a_link_to_a_hidden_folder_is_refused_as_that_folder(home: Path) -> None:
    (home / ".ssh").mkdir()
    (home / "code" / "keys").symlink_to(home / ".ssh")
    with pytest.raises(ProjectError, match="hidden"):
        check_folder(str(home / "code" / "keys"), home=home)


@pytest.mark.parametrize(
    "folder",
    [
        "/etc",
        "/usr/lib",
        "/usr",
        "/tmp",  # noqa: S108
        "/var",
        "/proc",
        "/dev",
    ],
)
def test_system_folders_are_never_granted(home: Path, folder: str) -> None:
    if not Path(folder).is_dir():
        pytest.skip(f"{folder} is not on this machine")
    with pytest.raises(ProjectError, match=r"system folder|home folder"):
        check_folder(folder, home=home)


def test_enzo_s_own_folders_are_never_granted(home: Path) -> None:
    enzo = home / "Enzo"
    (enzo / "notes").mkdir(parents=True)
    for folder in (enzo, enzo / "notes"):
        with pytest.raises(ProjectError, match="Enzo keeps its own files"):
            check_folder(str(folder), own=[enzo], home=home)
    # A folder that holds Enzo's would hold the user's memory too.
    with pytest.raises(ProjectError, match="Enzo keeps its own files"):
        check_folder(str(home / "code"), own=[home / "code" / "app" / "data"], home=home)


@pytest.mark.parametrize("raw", ["code/app", "", "a\x00b"])
def test_a_folder_is_named_by_its_full_path(home: Path, raw: str) -> None:
    with pytest.raises(ProjectError):
        check_folder(raw, home=home)


def test_a_missing_folder_or_a_file_is_not_a_project(home: Path) -> None:
    (home / "code" / "file.txt").write_text("x")
    for raw in (home / "nope", home / "code" / "file.txt"):
        with pytest.raises(ProjectError, match="not a folder"):
            check_folder(str(raw), home=home)


# -- inside a project ---------------------------------------------------------------------


@pytest.fixture
def project(home: Path) -> Project:
    root = (home / "code" / "app").resolve()
    (root / "src").mkdir()
    (root / "src" / "main.py").write_text("print('hi')\n")
    (root / ".git").mkdir()
    (root / ".git" / "config").write_text("[core]\n")
    return Project(id=1, name="app", path=root)


def test_paths_inside_the_project_resolve(project: Project) -> None:
    assert inside(project, "src/main.py") == project.path / "src" / "main.py"
    assert inside(project, "./src/../src/main.py") == project.path / "src" / "main.py"
    assert inside(project, str(project.path / "src" / "main.py")) == project.path / "src/main.py"
    assert inside(project, "new/file.py") == project.path / "new" / "file.py"
    assert inside(project, ".", folder_ok=True) == project.path


@pytest.mark.parametrize(
    "path",
    ["../outside.txt", "src/../../outside.txt", "/etc/passwd", "~/.ssh/id_rsa", "~"],
)
def test_paths_that_lead_out_are_refused(project: Project, path: str) -> None:
    with pytest.raises(ProjectError, match="not inside"):
        inside(project, path)


def test_links_that_lead_out_are_refused(project: Project, home: Path) -> None:
    secret = home / "secret.txt"
    secret.write_text("key")
    (project.path / "src" / "out.txt").symlink_to(secret)
    (project.path / "elsewhere").symlink_to(home)
    for path in ("src/out.txt", "elsewhere/secret.txt", "elsewhere/new.txt"):
        with pytest.raises(ProjectError, match="not inside"):
            inside(project, path)
    # A link that stays inside is fine.
    (project.path / "alias.py").symlink_to(project.path / "src" / "main.py")
    assert inside(project, "alias.py") == project.path / "src" / "main.py"


@pytest.mark.parametrize("path", [".git/config", ".GIT/config", "src/../.git/hooks/pre-commit"])
def test_git_s_own_folder_is_refused_whatever_its_case(project: Project, path: str) -> None:
    with pytest.raises(ProjectError, match=r"\.git"):
        inside(project, path)


def test_a_link_into_git_is_refused(project: Project) -> None:
    (project.path / "hooks").symlink_to(project.path / ".git")
    with pytest.raises(ProjectError, match=r"\.git"):
        inside(project, "hooks/config")


def test_the_project_folder_itself_is_not_a_file(project: Project) -> None:
    with pytest.raises(ProjectError, match="project folder itself"):
        inside(project, ".")


def test_a_project_whose_folder_became_a_link_is_refused(project: Project, home: Path) -> None:
    moved = home / "code" / "moved"
    project.path.rename(moved)
    project.path.symlink_to(home)  # the granted path now leads somewhere else
    with pytest.raises(ProjectError, match="grant the project again"):
        inside(project, "secret.txt")
    os.unlink(project.path)
    with pytest.raises(ProjectError, match="grant the project again"):
        inside(project, "src/main.py")


# -- the grants ---------------------------------------------------------------------------


async def test_grants_are_kept_listed_found_and_revoked(store: Store, home_tmp: Path) -> None:
    one = home_tmp / "work" / "shop"
    two = home_tmp / "play" / "shop"
    one.mkdir(parents=True)
    two.mkdir(parents=True)
    projects = Projects(store.engine)
    a = await projects.grant(str(one))
    assert await projects.grant(str(one)) == a  # granted once
    b = await projects.grant(str(two))
    assert [p.path for p in await projects.all()] == [one.resolve(), two.resolve()]
    assert await projects.find(str(a.id)) == a
    assert await projects.find(f"#{b.id}") == b
    assert await projects.find(str(two)) == b
    with pytest.raises(ProjectError, match="more than one project is called shop"):
        await projects.find("shop")
    assert await projects.revoke(str(a.id)) == a
    assert await projects.find("SHOP") == b
    with pytest.raises(ProjectError, match="not a project Enzo may work in"):
        await projects.find(str(one))


async def test_a_refused_folder_is_never_stored(store: Store, tmp_path: Path) -> None:
    projects = Projects(store.engine, own=[tmp_path / "enzo"])
    (tmp_path / "enzo").mkdir()
    with pytest.raises(ProjectError):
        await projects.grant(str(tmp_path / "enzo"))
    assert await projects.all() == []


def test_the_home_folder_is_named_as_people_type_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """A refusal names the home folder "~", never "~/."."""
    monkeypatch.setenv("HOME", "/home/me")
    assert shown(Path("/home/me")) == "~"
    assert shown(Path("/home/me/code")) == "~/code"
    assert shown(Path("/srv/app")) == "/srv/app"


def test_the_enzo_folder_needs_no_grant_and_the_refusal_says_what_to_use(home: Path) -> None:
    enzo, config = home / "Enzo", home / "code" / "settings"
    for folder in (enzo / "scripts", config):
        folder.mkdir(parents=True)
    for folder in (enzo, enzo / "scripts"):
        with pytest.raises(ProjectError, match=r"needs no grant.*files toolbox"):
            check_folder(str(folder), own=[enzo, config], workspace=enzo, home=home)
    # Its settings, and a folder that holds the Enzo folder, are still never worked in.
    for folder, workspace in ((config, enzo), (home / "code", home / "code" / "app")):
        with pytest.raises(ProjectError, match="Enzo keeps its own files"):
            check_folder(str(folder), own=[workspace, config], workspace=workspace, home=home)
