"""`enzo deploy` installs this exact release on the other machine the way its own install.sh
does: the tested dependency versions, every download checked against the release's SHA-256."""

from pathlib import Path
from typing import cast

import pytest

from enzo import __version__
from enzo.deploy import remote
from enzo.deploy.ssh import Remote, Result, SshError


class FakeRemote:
    def __init__(self) -> None:
        self.scripts: list[str] = []

    def script(self, text: str, *, timeout: float = 120) -> Result:
        self.scripts.append(text)
        if text == remote.FIND_ENZO:
            return Result(0, f"/home/u/.local/bin/enzo\nenzo {__version__}\n", "")
        return Result(0, "", "")


def test_by_default_the_release_install_script_runs_with_its_hash_checks() -> None:
    """Security review: deploy set ENZO_PACKAGE, so the other machine installed without the
    release's dependency versions or hashes."""
    fake = FakeRemote()
    assert remote.install(cast("Remote", fake), "/home/u", None) == "/home/u/.local/bin/enzo"
    script = fake.scripts[0]
    assert f'\nRELEASE="{__version__}"\n' in script
    assert "ENZO_PACKAGE=" not in script.split("\n", 1)[0]
    assert script.count('RELEASE=""') == 0


def test_a_named_requirement_is_installed_as_asked() -> None:
    fake = FakeRemote()
    remote.install(cast("Remote", fake), "/home/u", f"enzo-agent=={__version__}")
    assert fake.scripts[0].startswith(f"ENZO_PACKAGE=enzo-agent=={__version__}\n")
    assert '\nRELEASE=""\n' in fake.scripts[0]


class FailingSend(FakeRemote):
    """The wheel's upload fails (found 2026-12-23: ssh cut while sending): nothing may install."""

    def run(self, words: list[str], *, data: bytes | None = None, timeout: float = 120) -> Result:
        return Result(1, "", "sh: 1: cannot create …/enzo_agent.whl: Disk quota exceeded\n")


def test_a_wheel_that_was_not_sent_installs_nothing(tmp_path: Path) -> None:
    wheel = tmp_path / f"enzo_agent-{__version__}-py3-none-any.whl"
    wheel.write_bytes(b"PK fake wheel")
    fake = FailingSend()
    with pytest.raises(remote.DeployError, match=r"could not be sent there .*Disk quota exceeded"):
        remote.install(cast("Remote", fake), "/home/u", str(wheel))
    assert fake.scripts == []


def test_an_ssh_that_was_killed_is_a_cut_connection_not_a_result(tmp_path: Path) -> None:
    """ssh killed by a signal returned a negative code, which deploy read as an answer: the
    next step ran and failed with an empty reason (found 2026-12-23 on a GitHub runner)."""
    fake_ssh = tmp_path / "ssh"
    fake_ssh.write_text("#!/bin/sh\nkill -TERM $$\n")
    fake_ssh.chmod(0o755)
    with pytest.raises(SshError, match="was cut"):
        Remote("me@target", ssh=str(fake_ssh)).run(["true"])
