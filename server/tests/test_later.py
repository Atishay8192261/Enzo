"""What loads when Enzo starts, and what waits until it is used."""

import subprocess
import sys

import pytest

#: Loaded only once used: each provider's SDK, PDF making, sound decoding, and numpy.
WAITING = ("anthropic", "openai._client", "fpdf", "av._core", "numpy._core")


def _loaded(code: str) -> set[str]:
    """Which of them are loaded after ``code``, in a Python of its own."""
    code += f"\nimport sys; print(*[m for m in {WAITING!r} if m in sys.modules])"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)  # noqa: S603
    return set(done.stdout.split())


def test_the_gateway_starts_without_what_a_start_does_not_need() -> None:
    assert _loaded("import enzo.gateway.app") == set()


@pytest.mark.parametrize(
    ("api", "loads"),
    [("anthropic", "anthropic"), ("openai-responses", "openai._client")],
)
def test_only_the_connected_accounts_sdk_is_loaded_ahead(api: str, loads: str) -> None:
    code = f"""
from types import SimpleNamespace
import enzo.gateway.app
from enzo.brain.factory import warm
warm([SimpleNamespace(api={api!r})])"""
    assert _loaded(code) == {loads}


def test_a_package_that_waits_works_like_any_other() -> None:
    code = """
from enzo.later import later
import sys
fpdf = later("fpdf")
assert "fpdf.fpdf" not in sys.modules
assert later("fpdf") is fpdf
assert issubclass(fpdf.FPDF, object)
import fpdf as again
assert again is fpdf"""
    assert "fpdf" in _loaded(code)


def test_a_package_that_is_missing_says_so_at_once() -> None:
    from enzo.later import later  # noqa: PLC0415

    with pytest.raises(ModuleNotFoundError, match="no_such_package"):
        later("no_such_package")
