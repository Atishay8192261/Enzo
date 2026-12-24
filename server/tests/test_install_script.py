"""``install.sh`` asks uv for a native Python: on an Apple Silicon Mac an arm64 one, even when an
Intel (x86_64) Python is on PATH or the shell runs under Rosetta (#84). The tools are faked on
PATH, and the fake uv records what it was asked."""

import hashlib
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "install.sh"
SH = shutil.which("sh") or "/bin/sh"

FAKE_UV = r"""#!/bin/sh
if [ "$1" = "--version" ]; then echo "uv ${FAKE_UV_VERSION:-0.11.32} (fake)"; exit 0; fi
echo "$*" >> "$FAKE_LOG"
if [ "$1 $2" = "tool dir" ]; then echo "$HOME/.local/bin"; fi
if [ "$1 $2" = "pip install" ] && [ -n "${FAKE_PIP_FAIL:-}" ]; then
  echo "Hash mismatch for \`anyio==4.0.0\`" >&2
  exit 1
fi
exit 0
"""

# Like macOS: `uname -s` / `uname -m` (x86_64 for a shell under Rosetta); sysctl knows
# hw.optional.arm64 only on Apple Silicon (an Intel Mac answers "unknown oid" and fails).
FAKE_UNAME = '#!/bin/sh\n[ "$1" = "-m" ] && echo "$FAKE_ARCH" || echo "$FAKE_OS"\n'
# `id -u` answers FAKE_UID (a normal user unless a test says otherwise).
FAKE_ID = '#!/bin/sh\n[ "$1" = "-u" ] && echo "${FAKE_UID:-1000}" || /usr/bin/id "$@"\n'
FAKE_SYSCTL = r"""#!/bin/sh
[ "$1 $2" = "-n hw.optional.arm64" ] && [ -n "$FAKE_ARM64" ] && { echo "$FAKE_ARM64"; exit 0; }
echo "sysctl: unknown oid '$2'" >&2
exit 1
"""


# `sw_vers -productVersion`: the macOS version (nothing when FAKE_MACOS is empty).
FAKE_SW_VERS = '#!/bin/sh\necho "${FAKE_MACOS-26.1}"\n'


def install(tmp_path: Path, *, os_name: str, arch: str, arm64: str = "") -> list[str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    fakes = {"uv": FAKE_UV, "uname": FAKE_UNAME, "sysctl": FAKE_SYSCTL, "id": FAKE_ID}
    fakes["sw_vers"] = FAKE_SW_VERS
    for name, body in fakes.items():
        (bin_dir / name).write_text(body)
        (bin_dir / name).chmod(0o755)
    log = tmp_path / "uv.log"
    log.unlink(missing_ok=True)
    env = {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "HOME": str(tmp_path),
        "FAKE_LOG": str(log),
        "FAKE_OS": os_name,
        "FAKE_ARCH": arch,
        "FAKE_ARM64": arm64,
    }
    done = subprocess.run(  # noqa: S603 - our own script, fixed arguments
        [SH, str(SCRIPT)], env=env, capture_output=True, text=True, check=False, timeout=30
    )
    assert done.returncode == 0, done.stderr
    return [line for line in log.read_text().splitlines() if line.startswith("tool install")]


@pytest.mark.parametrize("arch", ["x86_64", "arm64"])
def test_an_apple_silicon_mac_gets_a_native_arm64_python(tmp_path: Path, arch: str) -> None:
    """#84: the shell may itself run under Rosetta (uname says x86_64): the hardware decides."""
    asked = install(tmp_path, os_name="Darwin", arch=arch, arm64="1")
    assert asked == [
        "tool install --quiet --upgrade --python cpython-3.13-macos-aarch64 enzo-agent"
    ]


@pytest.mark.parametrize(
    ("os_name", "arch", "arm64"),
    [("Linux", "x86_64", ""), ("Linux", "aarch64", "")],
)
def test_linux_gets_any_python_3_13(tmp_path: Path, os_name: str, arch: str, arm64: str) -> None:
    asked = install(tmp_path, os_name=os_name, arch=arch, arm64=arm64)
    assert asked == ["tool install --quiet --upgrade --python 3.13 enzo-agent"]


# curl that saves a canned file for `-o PATH URL` and logs the URL.
FAKE_CURL = r"""#!/bin/sh
out=""; url=""
while [ $# -gt 0 ]; do
  case "$1" in -o) out=$2; shift ;; -*) ;; *) url=$1 ;; esac
  shift
done
echo "$url" >> "$FAKE_CURL_LOG"
case "$url" in
  *uv-installer.sh) printf '%s' "$FAKE_INSTALLER" > "$out" ;;
  *) echo "anyio==4.0.0" > "$out" ;;
esac
"""
# What the fake uv installer does: put a fake uv where install.sh looks for it.
INSTALLER = 'mkdir -p "$HOME/.local/bin" && cp "$FAKE_UV_SOURCE" "$HOME/.local/bin/uv"\n'


def run_script(
    tmp_path: Path, script: str, *, with_uv: bool = True, **env: str
) -> tuple[subprocess.CompletedProcess[str], list[str], list[str]]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    fakes = {"uname": FAKE_UNAME, "sysctl": FAKE_SYSCTL, "curl": FAKE_CURL, "id": FAKE_ID}
    fakes["sw_vers"] = FAKE_SW_VERS
    if with_uv:
        fakes["uv"] = FAKE_UV
    for name, body in fakes.items():
        (bin_dir / name).write_text(body)
        (bin_dir / name).chmod(0o755)
    source = tmp_path / "uv-source"
    source.write_text(FAKE_UV)
    source.chmod(0o755)
    path = tmp_path / "install.sh"
    path.write_text(script)
    log, curl_log = tmp_path / "uv.log", tmp_path / "curl.log"
    done = subprocess.run(  # noqa: S603 - our own script, fixed arguments
        [SH, str(path)],
        env={
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "HOME": str(tmp_path),
            "FAKE_LOG": str(log),
            "FAKE_CURL_LOG": str(curl_log),
            "FAKE_OS": "Linux",
            "FAKE_ARCH": "x86_64",
            "FAKE_INSTALLER": INSTALLER,
            "FAKE_UV_SOURCE": str(source),
            **env,
        },
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    asked = log.read_text().splitlines() if log.exists() else []
    fetched = curl_log.read_text().splitlines() if curl_log.exists() else []
    return done, [a for a in asked if a.startswith("tool install")], fetched


def stamped(version: str) -> str:
    return SCRIPT.read_text().replace('RELEASE=""', f'RELEASE="{version}"', 1)


def test_a_release_installs_its_own_version_with_its_tested_dependencies(tmp_path: Path) -> None:
    """Security review M16: users got whatever dependency versions were newest that day."""
    done, asked, fetched = run_script(tmp_path, stamped("9.8.7"))
    assert done.returncode == 0, done.stderr
    release = "https://github.com/Atishay8192261/Enzo/releases/download/v9.8.7"
    assert fetched == [f"{release}/enzo-constraints.txt", f"{release}/enzo-requirements.txt"]
    assert len(asked) == 1
    assert asked[0].startswith("tool install --quiet --upgrade --python 3.13 --offline --no-build ")
    assert " --constraints " in asked[0]
    assert asked[0].endswith(" enzo-agent==9.8.7")


@pytest.mark.parametrize("arm64", ["", "0"])
def test_an_intel_mac_is_told_so_before_anything_is_downloaded(tmp_path: Path, arm64: str) -> None:
    """0.4.1 downloaded uv and Python there, then stopped on a package with no Intel build."""
    done, asked, fetched = run_script(
        tmp_path, stamped("9.8.7"), FAKE_OS="Darwin", FAKE_ARCH="x86_64", FAKE_ARM64=arm64
    )
    assert done.returncode != 0
    assert "Enzo needs a Mac with Apple silicon" in done.stderr
    assert "Nothing was downloaded" in done.stderr
    assert fetched == asked == []


@pytest.mark.parametrize("arch", ["arm64", "x86_64"])
@pytest.mark.parametrize("macos", ["13.7.8", "12.0"])
def test_an_older_macos_is_told_so_before_anything_is_downloaded(
    tmp_path: Path, macos: str, arch: str
) -> None:
    done, asked, fetched = run_script(
        tmp_path,
        stamped("9.8.7"),
        FAKE_OS="Darwin",
        FAKE_ARCH=arch,
        FAKE_ARM64="1",
        FAKE_MACOS=macos,
    )
    assert done.returncode != 0
    assert f"Enzo needs macOS 14 or newer, and this Mac has {macos}." in done.stderr
    assert fetched == asked == []


@pytest.mark.parametrize("macos", ["14.0", "15.8.3", "26.1", "", "unknown"])
def test_a_mac_that_can_run_enzo_or_does_not_say_its_version_installs(
    tmp_path: Path, macos: str
) -> None:
    done, asked, _ = run_script(
        tmp_path,
        SCRIPT.read_text(),
        FAKE_OS="Darwin",
        FAKE_ARCH="x86_64",  # an Intel terminal under Rosetta: the hardware decides
        FAKE_ARM64="1",
        FAKE_MACOS=macos,
    )
    assert done.returncode == 0, done.stderr
    assert asked == [
        "tool install --quiet --upgrade --python cpython-3.13-macos-aarch64 enzo-agent"
    ]


def uv_calls(tmp_path: Path) -> list[str]:
    return (tmp_path / "uv.log").read_text().splitlines()


def test_a_release_checks_every_download_by_hash_before_installing(tmp_path: Path) -> None:
    """Security review: `uv tool install` checks no hashes, so a changed file on PyPI (Enzo's own
    wheel or any dependency) installed and ran. Now every file is downloaded into a throwaway
    environment against the release's SHA-256 first, nothing built, and the real install uses
    only those files."""
    done, _, _ = run_script(tmp_path, stamped("9.8.7"))
    assert done.returncode == 0, done.stderr
    calls = uv_calls(tmp_path)
    check = next(i for i, call in enumerate(calls) if call.startswith("pip install"))
    install = next(i for i, call in enumerate(calls) if call.startswith("tool install"))
    assert check < install
    assert calls[check - 1].startswith("venv -q --python 3.13 ")
    assert " --require-hashes --no-build -r " in calls[check]
    assert calls[check].endswith("/requirements.txt")


def test_a_download_that_does_not_match_its_hash_installs_nothing(tmp_path: Path) -> None:
    done, asked, _ = run_script(tmp_path, stamped("9.8.7"), FAKE_PIP_FAIL="1")
    assert done.returncode != 0
    assert "did not match the SHA-256 this release pins" in done.stderr
    assert "nothing was installed" in done.stderr
    assert asked == []


def test_a_named_hash_file_is_checked_without_a_release(tmp_path: Path) -> None:
    done, asked, fetched = run_script(
        tmp_path,
        SCRIPT.read_text(),
        ENZO_PACKAGE="/w/enzo.whl",
        ENZO_CONSTRAINTS="/w/c.txt",
        ENZO_REQUIREMENTS="/w/r.txt",
    )
    assert done.returncode == 0, done.stderr
    assert fetched == []
    assert any(c.endswith("--require-hashes --no-build -r /w/r.txt") for c in uv_calls(tmp_path))
    assert asked == [
        "tool install --quiet --upgrade --python 3.13 --offline --no-build --constraints /w/c.txt "
        "/w/enzo.whl"
    ]


def test_a_named_constraints_file_is_used_as_is(tmp_path: Path) -> None:
    done, asked, fetched = run_script(
        tmp_path, stamped("9.8.7"), ENZO_PACKAGE="/w/enzo.whl", ENZO_CONSTRAINTS="/w/c.txt"
    )
    assert done.returncode == 0, done.stderr
    assert fetched == []
    assert asked == [
        "tool install --quiet --upgrade --python 3.13 --constraints /w/c.txt /w/enzo.whl"
    ]


def test_an_installer_that_is_not_the_pinned_one_is_not_run(tmp_path: Path) -> None:
    """Security review: uv's installer was piped from the web unpinned, unchecked."""
    done, asked, fetched = run_script(tmp_path, SCRIPT.read_text(), with_uv=False)
    assert done.returncode != 0
    assert "SHA-256 differs" in done.stderr
    assert fetched == ["https://github.com/astral-sh/uv/releases/download/0.11.32/uv-installer.sh"]
    assert not (tmp_path / ".local" / "bin" / "uv").exists()
    assert asked == []


def test_the_pinned_installer_runs_and_enzo_installs(tmp_path: Path) -> None:
    digest = hashlib.sha256(INSTALLER.encode()).hexdigest()
    script = re.sub(
        r'UV_INSTALLER_SHA256="[0-9a-f]+"', f'UV_INSTALLER_SHA256="{digest}"', SCRIPT.read_text()
    )
    done, asked, _ = run_script(tmp_path, script, with_uv=False)
    assert done.returncode == 0, done.stderr
    assert asked == ["tool install --quiet --upgrade --python 3.13 enzo-agent"]


def test_under_sudo_it_stops_before_installing_anything(tmp_path: Path) -> None:
    """Security review: `curl … | sudo sh` installed Enzo for root, with root-owned files in the
    user's home and Enzo's tools and browser (unsandboxed) running as root."""
    done, asked, fetched = run_script(tmp_path, stamped("9.8.7"), FAKE_UID="0", SUDO_USER="atie")
    assert done.returncode != 0
    assert "without sudo" in done.stderr
    assert asked == []
    assert fetched == []


def test_plain_root_installs_with_a_warning(tmp_path: Path) -> None:
    """A server signed in to as root (no sudo) still works: deploying there is supported."""
    done, asked, _ = run_script(tmp_path, SCRIPT.read_text(), FAKE_UID="0")
    assert done.returncode == 0, done.stderr
    assert "you're root" in done.stderr
    assert asked == ["tool install --quiet --upgrade --python 3.13 enzo-agent"]


def test_a_normal_user_gets_no_warning(tmp_path: Path) -> None:
    done, asked, _ = run_script(tmp_path, SCRIPT.read_text())
    assert done.returncode == 0, done.stderr
    assert "root" not in done.stderr
    assert asked == ["tool install --quiet --upgrade --python 3.13 enzo-agent"]


def test_it_ends_with_how_to_start_and_the_optional_always_on_step(tmp_path: Path) -> None:
    """The default is to run Enzo while it is used; always-on is one optional command
    (Atishay, 2026-12-23, after measuring each way to run it)."""
    done, _, _ = run_script(tmp_path, SCRIPT.read_text())
    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    start = next(i for i, line in enumerate(lines) if line.endswith("start it with:  enzo"))
    always = next(i for i, line in enumerate(lines) if "enzo service install" in line)
    assert start < always
    assert lines[always].startswith("Optional")


def pinned_installer_script(version: str = "") -> str:
    """install.sh, with the fake uv installer's SHA-256 pinned (and a release stamped)."""
    digest = hashlib.sha256(INSTALLER.encode()).hexdigest()
    script = stamped(version) if version else SCRIPT.read_text()
    return re.sub(r'UV_INSTALLER_SHA256="[0-9a-f]+"', f'UV_INSTALLER_SHA256="{digest}"', script)


@pytest.mark.parametrize("old", ["0.10.9", "0.9.30", "garbage"])
def test_an_older_uv_gets_the_pinned_one_installed_next_to_it(tmp_path: Path, old: str) -> None:
    """Security review: any uv found was used, however old (the hash checks need a recent one)."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "uv").write_text(FAKE_UV.replace("${FAKE_UV_VERSION:-0.11.32}", old))
    (bin_dir / "uv").chmod(0o755)
    done, asked, fetched = run_script(tmp_path, pinned_installer_script(), with_uv=False)
    assert done.returncode == 0, done.stderr
    assert f"The uv at {bin_dir / 'uv'} is older than 0.11.0" in done.stdout
    assert "Using uv at" not in done.stdout
    assert fetched == ["https://github.com/astral-sh/uv/releases/download/0.11.32/uv-installer.sh"]
    assert (tmp_path / ".local" / "bin" / "uv").exists()
    assert asked == ["tool install --quiet --upgrade --python 3.13 enzo-agent"]


@pytest.mark.parametrize("version", ["0.11.0", "0.11.32", "0.12.1", "1.0.0"])
def test_a_recent_enough_uv_is_used_as_found(tmp_path: Path, version: str) -> None:
    done, asked, fetched = run_script(tmp_path, SCRIPT.read_text(), FAKE_UV_VERSION=version)
    assert done.returncode == 0, done.stderr
    assert f"Using uv at {tmp_path / 'bin' / 'uv'}" in done.stdout
    assert fetched == []
    assert asked == ["tool install --quiet --upgrade --python 3.13 enzo-agent"]


def test_a_new_terminal_finds_enzo_even_when_uv_came_from_elsewhere(tmp_path: Path) -> None:
    """With Homebrew's uv nothing had put ~/.local/bin on the PATH, so "open a new terminal" was
    not true: only uv's own installer did that."""
    done, _, _ = run_script(tmp_path, SCRIPT.read_text())
    assert done.returncode == 0, done.stderr
    assert "Open a new terminal" in done.stdout
    calls = uv_calls(tmp_path)
    assert calls.index("--quiet tool update-shell") > calls.index(
        "tool install --quiet --upgrade --python 3.13 enzo-agent"
    )
