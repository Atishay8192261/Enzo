"""The installed product (#23): the terminal app download, the gateway serving the web app, and
migrations shipped inside the package."""

import asyncio
import hashlib
import json
import lzma
from dataclasses import replace
from importlib import resources
from pathlib import Path

import httpx2
import pytest
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import create_async_engine

from enzo import __version__, tui
from enzo.config import Settings
from enzo.gateway.app import create_app
from enzo.paths import data_dir, state_dir
from enzo.store.migrate import upgrade
from tests.pg import create_database, drop_database

BINARY = b"\x7fELF pretend terminal app"
PACKED = lzma.compress(BINARY)
ASSET = tui.Asset(
    name="enzo-tui-linux-x64.xz",
    sha256=hashlib.sha256(PACKED).hexdigest(),
    size=len(PACKED),
    binary_sha256=hashlib.sha256(BINARY).hexdigest(),
    binary_size=len(BINARY),
)


@pytest.fixture
def released(monkeypatch: pytest.MonkeyPatch) -> None:
    """This package as a release would ship it, on linux-x64."""
    monkeypatch.setattr(tui, "release_assets", lambda: {"linux-x64": ASSET})
    monkeypatch.setattr(tui, "current_platform", lambda: "linux-x64")
    monkeypatch.delenv("ENZO_TUI", raising=False)


def github(body: bytes, seen: list[str]) -> httpx2.Client:
    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(str(request.url))
        if "/releases/download/" in str(request.url):  # GitHub redirects to its file host
            return httpx2.Response(302, headers={"location": "https://objects.example/enzo-tui"})
        return httpx2.Response(200, content=body)

    return httpx2.Client(transport=httpx2.MockTransport(handler))


@pytest.mark.usefixtures("released")
def test_the_terminal_app_is_downloaded_once_and_verified(tmp_path: Path) -> None:
    seen: list[str] = []
    with github(PACKED, seen) as http:
        binary = tui.ensure(tmp_path, http)
        assert binary.read_bytes() == BINARY
        assert binary.stat().st_mode & 0o777 == 0o700
        assert tmp_path.stat().st_mode & 0o777 == 0o700  # the data folder is private too
        assert seen[0] == (
            f"https://github.com/Atishay8192261/Enzo/releases/download/v{__version__}/enzo-tui-linux-x64.xz"
        )
        tui.ensure(tmp_path, http)
    assert len(seen) == 2  # one download (with its redirect), then the verified copy is reused


@pytest.mark.usefixtures("released")
def test_a_download_that_does_not_match_the_release_is_refused(tmp_path: Path) -> None:
    with (
        github(b"something else entirely", []) as http,
        pytest.raises(tui.TuiError, match="does not match this release"),
    ):
        tui.ensure(tmp_path, http)
    assert not list((tmp_path / "bin").iterdir())  # nothing half-written is left to run


@pytest.mark.usefixtures("released")
def test_a_download_larger_than_the_release_stops_before_the_hash(tmp_path: Path) -> None:
    """Security review: a huge reply filled the disk first, the hash said no only after."""
    with (
        github(PACKED + b"\0" * 100_000, []) as http,
        pytest.raises(tui.TuiError, match="larger than this release's terminal app"),
    ):
        tui.ensure(tmp_path, http)
    assert not list((tmp_path / "bin").iterdir())


@pytest.mark.usefixtures("released")
def test_no_connection_says_so_and_leaves_nothing_half_written(tmp_path: Path) -> None:
    def offline(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("no route to host", request=request)

    with (
        httpx2.Client(transport=httpx2.MockTransport(offline)) as http,
        pytest.raises(tui.TuiError, match=r"GitHub could not be reached\. Check your connection"),
    ):
        tui.ensure(tmp_path, http)
    assert not list((tmp_path / "bin").iterdir())


@pytest.mark.usefixtures("released")
def test_a_tampered_copy_on_disk_is_replaced(tmp_path: Path) -> None:
    target = tui.path(tmp_path)
    target.parent.mkdir(parents=True)
    target.write_bytes(b"changed after download")
    with github(PACKED, []) as http:
        assert tui.ensure(tmp_path, http).read_bytes() == BINARY


@pytest.mark.usefixtures("released")
def test_the_terminal_apps_of_earlier_versions_are_removed(tmp_path: Path) -> None:
    """Every update left the old one behind, over 100 MB each time."""
    old = tmp_path / "bin" / "enzo-tui-0.0.1"
    old.parent.mkdir()
    old.write_bytes(BINARY)
    with github(b"broken", []) as http, pytest.raises(tui.TuiError):
        tui.ensure(tmp_path, http)
    assert old.exists()  # only once the new one is in place
    with github(PACKED, []) as http:
        target = tui.ensure(tmp_path, http)
    assert list(old.parent.iterdir()) == [target]


@pytest.mark.usefixtures("released")
@pytest.mark.parametrize(
    "packed",
    [b"not xz at all", lzma.compress(b"another binary"), lzma.compress(BINARY * 1000), PACKED[:-9]],
    ids=["not packed", "another binary", "larger inside", "cut off"],
)
def test_what_is_inside_is_checked_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, packed: bytes
) -> None:
    pinned = replace(ASSET, sha256=hashlib.sha256(packed).hexdigest(), size=len(packed))
    monkeypatch.setattr(tui, "release_assets", lambda: {"linux-x64": pinned})
    with (
        github(packed, []) as http,
        pytest.raises(tui.TuiError, match="does not match this release"),
    ):
        tui.ensure(tmp_path, http)
    assert not list((tmp_path / "bin").iterdir())


def test_a_copy_not_built_as_a_release_says_what_to_do(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ENZO_TUI", raising=False)
    monkeypatch.setattr(tui, "release_assets", lambda: None)
    with github(PACKED, []) as http, pytest.raises(tui.TuiError, match=r"scripts/dev\.sh"):
        tui.ensure(tmp_path, http)


def test_release_metadata_must_match_this_version(monkeypatch: pytest.MonkeyPatch) -> None:
    stale = json.dumps({"version": "0.0.1", "tui": {}})

    class Files:
        def __truediv__(self, _name: str) -> "Files":
            return self

        def read_text(self, encoding: str) -> str:
            return stale

    monkeypatch.setattr("enzo.tui.resources.files", lambda _pkg: Files())
    assert tui.release_assets() is None


def test_unsupported_platforms_are_named(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("enzo.tui.platform.system", lambda: "Windows")
    monkeypatch.setattr("enzo.tui.platform.machine", lambda: "AMD64")
    with pytest.raises(tui.TuiError, match="on Windows, use WSL"):
        tui.current_platform()


def test_folders_follow_xdg_and_enzo_overrides(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ENZO_DATA_DIR", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    assert data_dir() == tmp_path / "xdg" / "enzo"
    monkeypatch.setenv("ENZO_STATE_DIR", str(tmp_path / "s"))
    assert state_dir() == tmp_path / "s"


async def test_the_gateway_answers_under_api_and_serves_the_web_app(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    web = tmp_path / "enzo"
    (web / "webapp").mkdir(parents=True)
    (web / "webapp" / "index.html").write_text("<!doctype html><title>Enzo</title>")
    monkeypatch.setattr("enzo.gateway.app.resources.files", lambda _pkg: web)
    app = create_app(Settings(env="dev"))
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://127.0.0.1:8787") as c:
        assert (await c.get("/api/healthz")).json()["status"] == "ok"  # the web app's path
        assert (await c.get("/healthz")).json()["status"] == "ok"  # the terminal app's path
        page = await c.get("/")
        assert page.status_code == 200
        assert "<title>Enzo</title>" in page.text
    async with httpx2.AsyncClient(transport=transport, base_url="http://evil.example") as c:
        assert (await c.get("/healthz")).status_code == 400  # DNS rebinding is refused


def test_a_url_with_percent_escapes_migrates() -> None:
    """The bundled server's URL, once SQLAlchemy renders it, escapes its socket path
    (``host=%2F...``): `enzo eval` and `enzo verify` migrate such URLs (configparser reads "%")."""
    name, url = create_database()
    try:
        password = make_url(url).password or ""
        escaped = url.replace(f":{password}@", f":%{ord(password[0]):02X}{password[1:]}@", 1)
        assert "%" in escaped
        upgrade(escaped)
    finally:
        drop_database(name)


def test_migrations_ship_inside_the_package() -> None:
    name, url = create_database()
    try:
        upgrade(url)  # no alembic.ini: the installed path, before any event loop runs

        async def head() -> object:
            engine = create_async_engine(url)
            async with engine.connect() as conn:
                found = (
                    await conn.execute(text("SELECT version_num FROM alembic_version"))
                ).scalar()
            await engine.dispose()
            return found

        # The newest migration in the package: every one of them ran.
        versions = resources.files("enzo") / "migrations" / "versions"
        newest = max(f.name.split("_", 1)[0] for f in versions.iterdir() if f.name[:4].isdigit())
        assert asyncio.run(head()) == newest
    finally:
        drop_database(name)
