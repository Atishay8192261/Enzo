"""Enzo's portable pgvector in the bundled Postgres (ADR 0016 decision 8): fetched once, verified,
swapped in atomically, and pgvector off (never the wheel's own library) when it cannot be."""

import hashlib
import os
from pathlib import Path

import httpx2
import pytest

from enzo import __version__, bundled_vector, tui
from enzo.bundled_vector import Build, Install, Pins

PORTABLE = b"\x7fELF pretend portable vector library"
WHEELS_OWN = b"\x7fELF pretend vector library built with -march=native"
BUILD = Build(
    name="enzo-pgvector-0.8.7-linux-x64.so",
    sha256=hashlib.sha256(PORTABLE).hexdigest(),
    size=len(PORTABLE),
)
PINS = Pins(version="0.8.7", pgserver="0.7.2", builds={"linux-x64": BUILD})


@pytest.fixture(autouse=True)
def linux_x64(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tui, "current_platform", lambda: "linux-x64")
    monkeypatch.delenv("ENZO_RELEASE_BASE", raising=False)


@pytest.fixture
def install(tmp_path: Path) -> Install:
    """A bundled Postgres as the wheel installs it, with its own (unportable) library."""
    found = Install(root=tmp_path / "site" / "pginstall", pgserver="0.7.2")
    found.library.parent.mkdir(parents=True)
    found.library.write_bytes(WHEELS_OWN)
    control = found.root / "share" / "postgresql" / "extension" / "vector.control"
    control.parent.mkdir(parents=True)
    control.write_text(
        "comment = 'vector data type'\ndefault_version = '0.8.7'\n"
        "module_pathname = '$libdir/vector'\n",
        encoding="utf-8",
    )
    return found


def release(body: bytes, seen: list[str]) -> httpx2.Client:
    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(str(request.url))
        if "/releases/download/" in str(request.url):  # GitHub redirects to its file host
            return httpx2.Response(302, headers={"location": "https://objects.example/vector"})
        return httpx2.Response(200, content=body)

    return httpx2.Client(transport=httpx2.MockTransport(handler))


def offline() -> httpx2.Client:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("no network", request=request)

    return httpx2.Client(transport=httpx2.MockTransport(handler))


def test_the_portable_build_is_downloaded_verified_and_swapped_in(
    install: Install, tmp_path: Path
) -> None:
    seen: list[str] = []
    with release(PORTABLE, seen) as http:
        status = bundled_vector.ensure(tmp_path / "data", http, install=install, pinned=PINS)
    assert status.usable
    assert status.state == "portable"
    assert install.library.read_bytes() == PORTABLE
    assert install.library.stat().st_mode & 0o777 == 0o755  # Postgres may run as its own user
    assert seen[0] == (
        f"https://github.com/Atishay8192261/Enzo/releases/download/v{__version__}/{BUILD.name}"
    )
    assert status.setting() == "ALTER ROLE CURRENT_USER RESET enzo.pgvector;"
    # The verified copy stays in Enzo's private data folder; nothing else is left behind.
    assert (tmp_path / "data" / "pgvector" / BUILD.name).read_bytes() == PORTABLE
    assert (tmp_path / "data" / "pgvector").stat().st_mode & 0o777 == 0o700
    assert sorted(p.name for p in install.library.parent.iterdir()) == [install.library.name]


def test_once_in_place_a_start_needs_no_network(install: Install, tmp_path: Path) -> None:
    with release(PORTABLE, []) as http:
        bundled_vector.ensure(tmp_path / "data", http, install=install, pinned=PINS)
    with offline() as http:
        status = bundled_vector.ensure(tmp_path / "data", http, install=install, pinned=PINS)
    assert status.state == "portable"


def test_a_reinstall_gets_the_build_back_from_the_data_folder_offline(
    install: Install, tmp_path: Path
) -> None:
    """`uv tool install --reinstall` puts the wheel's library back: the copy Enzo kept is used."""
    with release(PORTABLE, []) as http:
        bundled_vector.ensure(tmp_path / "data", http, install=install, pinned=PINS)
    install.library.unlink()
    install.library.write_bytes(WHEELS_OWN)
    with offline() as http:
        status = bundled_vector.ensure(tmp_path / "data", http, install=install, pinned=PINS)
    assert status.state == "portable"
    assert install.library.read_bytes() == PORTABLE


def test_a_tampered_download_is_refused_and_never_used(install: Install, tmp_path: Path) -> None:
    with release(b"\x7fELF something else entirely!!!!!!", []) as http:
        status = bundled_vector.ensure(tmp_path / "data", http, install=install, pinned=PINS)
    assert not status.usable
    assert status.state == "unavailable"
    assert "does not match this release" in status.detail
    assert not install.library.exists()  # nor the wheel's own: nothing can load an unchecked one
    assert status.setting() == "ALTER ROLE CURRENT_USER SET enzo.pgvector = 'off';"
    assert sorted(os.listdir(tmp_path / "data" / "pgvector")) == [".lock"]  # no partial file


def test_a_tampered_copy_in_the_data_folder_is_fetched_again(
    install: Install, tmp_path: Path
) -> None:
    kept = tmp_path / "data" / "pgvector" / BUILD.name
    kept.parent.mkdir(parents=True)
    kept.write_bytes(b"\x7fELF changed on disk after it was checked")
    seen: list[str] = []
    with release(PORTABLE, seen) as http:
        status = bundled_vector.ensure(tmp_path / "data", http, install=install, pinned=PINS)
    assert status.state == "portable"
    assert seen  # downloaded again
    assert install.library.read_bytes() == PORTABLE


def test_a_download_larger_than_the_build_is_cut_off(install: Install, tmp_path: Path) -> None:
    with release(PORTABLE + b"\0" * 10_000_000, []) as http:
        status = bundled_vector.ensure(tmp_path / "data", http, install=install, pinned=PINS)
    assert status.state == "unavailable"
    assert "larger than" in status.detail


def test_offline_on_the_first_start_pgvector_is_off_and_tried_again_next_start(
    install: Install, tmp_path: Path
) -> None:
    with offline() as http:
        status = bundled_vector.ensure(tmp_path / "data", http, install=install, pinned=PINS)
    assert not status.usable
    assert status.state == "unavailable"
    assert "could not be downloaded (no connection: ConnectError)" in status.detail
    assert not install.library.exists()
    with release(PORTABLE, []) as http:
        again = bundled_vector.ensure(tmp_path / "data", http, install=install, pinned=PINS)
    assert again.state == "portable"
    assert install.library.read_bytes() == PORTABLE


def test_the_library_is_replaced_never_written_in_place(install: Install, tmp_path: Path) -> None:
    """uv hard-links installed files to its cache: writing into the file would change the cache
    (and every other environment linked to it). A rename leaves the other link untouched."""
    cache = tmp_path / "uv-cache-vector.so"
    install.library.unlink()
    cache.write_bytes(WHEELS_OWN)
    os.link(cache, install.library)
    before = install.library.stat().st_ino
    with release(PORTABLE, []) as http:
        bundled_vector.ensure(tmp_path / "data", http, install=install, pinned=PINS)
    assert cache.read_bytes() == WHEELS_OWN
    assert install.library.read_bytes() == PORTABLE
    assert install.library.stat().st_ino != before


def test_swap_in_refuses_a_copy_that_is_not_the_pinned_bytes(tmp_path: Path) -> None:
    target = tmp_path / "vector.so"
    target.write_bytes(WHEELS_OWN)
    source = tmp_path / "copy.so"
    source.write_bytes(b"\x7fELF not what was pinned")
    with pytest.raises(bundled_vector.PgvectorError):
        bundled_vector.swap_in(source, target, BUILD.sha256)
    assert target.read_bytes() == WHEELS_OWN  # untouched: the old library or the new, never half
    assert sorted(p.name for p in tmp_path.iterdir()) == ["copy.so", "vector.so"]


def test_swap_in_leaves_the_old_library_whole_when_the_copy_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "vector.so"
    target.write_bytes(WHEELS_OWN)
    source = tmp_path / "copy.so"
    source.write_bytes(PORTABLE)

    def disk_full(_fd: int) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(bundled_vector.os, "fsync", disk_full)
    with pytest.raises(OSError, match="No space"):
        bundled_vector.swap_in(source, target, BUILD.sha256)
    assert target.read_bytes() == WHEELS_OWN
    assert sorted(p.name for p in tmp_path.iterdir()) == ["copy.so", "vector.so"]


def test_a_read_only_install_keeps_pgvector_off(
    install: Install, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing in the install can be changed (as root a chmod would not stop it, so the refusal
    is simulated): pgvector stays off through the setting, and Enzo says how to fix it."""

    def refused(*_args: object, **_kwargs: object) -> tuple[int, str]:
        raise PermissionError(13, "Permission denied")

    def cannot_remove(_self: Path, *, missing_ok: bool = False) -> None:
        del missing_ok
        raise PermissionError(13, "Permission denied")

    with release(PORTABLE, []) as http:
        bundled_vector._fetched(private(tmp_path / "data" / "pgvector"), BUILD, http)
    monkeypatch.setattr(bundled_vector.tempfile, "mkstemp", refused)
    monkeypatch.setattr(Path, "unlink", cannot_remove)
    with offline() as http:
        status = bundled_vector.ensure(tmp_path / "data", http, install=install, pinned=PINS)
    assert not status.usable
    assert status.state == "read_only"
    assert "is read-only" in status.detail
    assert install.library.read_bytes() == WHEELS_OWN  # still there, but never used
    assert status.setting() == "ALTER ROLE CURRENT_USER SET enzo.pgvector = 'off';"


def test_a_copy_not_built_as_a_release_leaves_the_files_alone(
    install: Install, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bundled_vector, "pins", lambda: None)
    with offline() as http:
        status = bundled_vector.ensure(tmp_path / "data", http, install=install)
    assert status.state == "source"
    assert not status.usable
    assert install.library.read_bytes() == WHEELS_OWN
    assert not (tmp_path / "data").exists()


@pytest.mark.parametrize(("pgserver", "control"), [("0.7.3", "0.8.7"), ("0.7.2", "0.8.8")])
def test_another_bundled_postgres_than_the_release_built_for_keeps_pgvector_off(
    install: Install, tmp_path: Path, pgserver: str, control: str
) -> None:
    other = Install(root=install.root, pgserver=pgserver)
    path = install.root / "share" / "postgresql" / "extension" / "vector.control"
    path.write_text(f"default_version = '{control}'\n", encoding="utf-8")
    with release(PORTABLE, []) as http:
        status = bundled_vector.ensure(tmp_path / "data", http, install=other, pinned=PINS)
    assert status.state == "mismatch"
    assert "enzo update" in status.detail
    assert not install.library.exists()


def test_a_platform_without_a_build_keeps_pgvector_off(install: Install, tmp_path: Path) -> None:
    pinned = Pins(version="0.8.7", pgserver="0.7.2", builds={"darwin-arm64": BUILD})
    with release(PORTABLE, []) as http:
        status = bundled_vector.ensure(tmp_path / "data", http, install=install, pinned=pinned)
    assert status.state == "mismatch"
    assert "no pgvector build for linux-x64" in status.detail


def test_a_mirror_serves_the_build_and_the_pin_still_decides(
    install: Install, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ENZO_RELEASE_BASE", "http://127.0.0.1:8899/")
    seen: list[str] = []
    with release(PORTABLE, seen) as http:
        bundled_vector.ensure(tmp_path / "data", http, install=install, pinned=PINS)
    assert seen == [f"http://127.0.0.1:8899/v{__version__}/{BUILD.name}"]


def test_inspect_tells_doctor_what_is_in_place_without_changing_anything(
    install: Install, tmp_path: Path
) -> None:
    assert bundled_vector.inspect(install, PINS).state == "pending"
    assert install.library.read_bytes() == WHEELS_OWN
    with release(PORTABLE, []) as http:
        bundled_vector.ensure(tmp_path / "data", http, install=install, pinned=PINS)
    found = bundled_vector.inspect(install, PINS)
    assert found.state == "portable"
    assert found.detail == "pgvector 0.8.7, Enzo's portable build (runs on any processor)"


def test_release_pins_are_read_from_the_package(monkeypatch: pytest.MonkeyPatch) -> None:
    meta = {
        "version": __version__,
        "tui": {},
        "pgvector": {
            "version": "0.8.7",
            "pgserver": "0.7.2",
            "builds": {"linux-x64": {"name": BUILD.name, "sha256": BUILD.sha256, "size": 3}},
        },
    }
    monkeypatch.setattr(tui, "release_meta", lambda: meta)
    pinned = bundled_vector.pins()
    assert pinned is not None
    assert pinned.builds["linux-x64"].name == BUILD.name
    monkeypatch.setattr(tui, "release_meta", lambda: None)
    assert bundled_vector.pins() is None


def test_the_installed_pgserver_is_the_one_enzo_pins() -> None:
    """pyproject pins pixeltable-pgserver exactly: the release's builds are for that one."""
    found = bundled_vector.bundled()
    assert found.pgserver == "0.7.2"
    assert found.pgvector == "0.8.7"
    assert found.library.is_file()


def private(path: Path) -> Path:
    path.mkdir(parents=True, mode=0o700)
    return path
