"""`enzo deploy` installs this exact release on the other machine the way its own install.sh
does: the tested dependency versions, every download checked against the release's SHA-256."""

from typing import cast

from enzo import __version__
from enzo.deploy import remote
from enzo.deploy.ssh import Remote, Result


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
