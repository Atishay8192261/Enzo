"""The small app that starts Enzo on a Mac (ADR 0134). What it lets in, and that launchd starts it,
is proven on a Mac; here: what the package holds and where it goes."""

import hashlib
import plistlib
import stat
import tarfile
from pathlib import Path

import pytest

from enzo.deploy import mac_app, service

#: The app that users' Screen Recording and Accessibility switches are tied to.
KEPT = "72572deebfaa0b11c2a919aee2cb2b3affc05e2c1a9d428f30d2fa640c55665b"


def test_the_built_app_never_changes() -> None:
    """If this fails, every Mac user has to turn both switches on again after the update. Change
    the app only for a reason worth that, and say so in the release's notes."""
    found = hashlib.sha256()
    with tarfile.open(mac_app.BUILT) as built:
        for item in sorted(built.getmembers(), key=lambda m: m.name):
            packed = built.extractfile(item)
            found.update(item.name.encode() + (packed.read() if packed else b""))
    assert found.hexdigest() == KEPT


@pytest.fixture
def exe(tmp_path: Path) -> Path:
    """`enzo` as uv installs it: a link in ~/.local/bin to the tool's own environment."""
    tool = tmp_path / ".local/share/uv/tools/enzo-agent"
    (tool / "bin").mkdir(parents=True)
    (tool / "pyvenv.cfg").touch()
    (tool / "bin" / "enzo").touch()
    link = tmp_path / ".local/bin/enzo"
    link.parent.mkdir(parents=True)
    link.symlink_to(tool / "bin" / "enzo")
    return link


def test_it_is_put_in_place_once_and_only_mended_after(exe: Path, tmp_path: Path) -> None:
    app = mac_app.ready(exe, tmp_path)
    assert app == tmp_path / ".local/share/enzo/Enzo.app/Contents/MacOS/Enzo"
    assert app.stat().st_mode & stat.S_IXUSR
    link = tmp_path / ".local/share/enzo/program"
    assert link.readlink() == exe.resolve().parent.parent
    info = plistlib.loads((app.parents[1] / "Info.plist").read_bytes())
    assert info["CFBundleIdentifier"] == mac_app.BUNDLE_ID
    assert info["LSUIElement"] is True  # no window, no Dock icon

    first = app.stat().st_ino
    assert mac_app.ready(exe, tmp_path) == app  # an update, or a new install over it
    assert app.stat().st_ino == first
    app.write_bytes(b"damaged")
    mac_app.ready(exe, tmp_path)
    assert app.read_bytes() != b"damaged"

    mac_app.remove(tmp_path)
    assert list((tmp_path / ".local/share/enzo").iterdir()) == []


def test_launchd_starts_the_app_and_tells_it_nothing(exe: Path, tmp_path: Path) -> None:
    app = mac_app.ready(exe, tmp_path)
    plist = plistlib.loads(service.launchd_plist(exe, 8787, tmp_path / "log", app))
    assert plist["ProgramArguments"] == [str(app)]
    assert "EnvironmentVariables" not in plist
    assert plist["AssociatedBundleIdentifiers"] == ["dev.atie.enzo"]


@pytest.mark.parametrize("why", ["not an environment", "no app in the package", "no place for it"])
def test_enzo_stays_on_without_it(
    exe: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, why: str
) -> None:
    if why == "not an environment":
        (exe.resolve().parent.parent / "pyvenv.cfg").unlink()
    elif why == "no app in the package":
        monkeypatch.setattr(mac_app, "BUILT", tmp_path / "none.tar.gz")
    else:
        (tmp_path / ".local/share/enzo").touch()
    assert mac_app.ready(exe, tmp_path) is None
    plist = plistlib.loads(service.launchd_plist(exe, 8787, tmp_path / "log", None))
    assert plist["ProgramArguments"][0] == str(exe)


def test_a_deleted_app_is_said_at_once_so_that_opening_enzo_mends_it(
    exe: Path, tmp_path: Path
) -> None:
    """launchd itself never says that a program is gone."""
    mgr = service.Launchd(tmp_path)
    mgr.plist_path.parent.mkdir(parents=True)
    app = mac_app.ready(exe, tmp_path)
    mgr.plist_path.write_bytes(service.launchd_plist(exe, 8787, tmp_path / "log", app))
    mac_app.remove(tmp_path)
    with pytest.raises(service.ServiceError, match="is gone"):
        mgr.start()
