"""The gateway token of an installed Enzo (ADR 0097)."""

import contextlib
import stat
from collections.abc import Iterator
from pathlib import Path

import pytest

from enzo import cli, gateway_token, launcher
from enzo.tools import shell
from tests.fakes import fake_key


@pytest.fixture(autouse=True)
def no_configured_token(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("ENZO_API_TOKEN", raising=False)
    monkeypatch.setenv("ENZO_STATE_DIR", str(tmp_path / "state"))


def test_the_token_file_is_made_once_and_only_the_user_reads_it(tmp_path: Path) -> None:
    first = gateway_token.local_token(tmp_path)
    assert len(first) >= 32
    assert stat.S_IMODE((tmp_path / gateway_token.FILE).stat().st_mode) == 0o600
    assert gateway_token.local_token(tmp_path) == first


def test_a_client_never_makes_the_token(tmp_path: Path) -> None:
    assert gateway_token.known_token(tmp_path) is None
    assert not (tmp_path / gateway_token.FILE).exists()
    made = gateway_token.local_token(tmp_path)
    assert gateway_token.known_token(tmp_path) == made


def test_a_configured_token_wins_over_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gateway_token.local_token(tmp_path)
    configured = fake_key("configured")
    monkeypatch.setenv("ENZO_API_TOKEN", configured)
    assert gateway_token.known_token(tmp_path) == configured
    assert gateway_token.serving_token(tmp_path).get_secret_value() == configured


def test_the_gateway_settings_use_the_file_token_when_none_is_configured(tmp_path: Path) -> None:
    served = gateway_token.serving_token(tmp_path).get_secret_value()
    assert served == gateway_token.local_token(tmp_path)


def test_enzo_token_prints_it(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    assert cli.main(["token"]) == 0
    printed = capsys.readouterr().out.strip()
    assert printed == gateway_token.known_token(tmp_path / "state")


def test_the_terminal_app_gets_the_token_and_a_command_does_not(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    token = fake_key("gateway")
    runs: list[dict[str, str]] = []

    @contextlib.contextmanager
    def gateway(_dep: object = None) -> Iterator[launcher.Gateway]:
        yield launcher.Gateway("http://127.0.0.1:8787", started=False, token=token)

    def call(_argv: list[str], *, env: dict[str, str]) -> int:
        runs.append(env)
        return 0

    monkeypatch.setattr("enzo.cli.tui.ensure", lambda *_a, **_k: tmp_path / "enzo-tui")
    monkeypatch.setattr("enzo.cli._gateway", gateway)
    monkeypatch.setattr("enzo.cli.subprocess.call", call)
    assert cli.main(["--local"]) == 0
    assert runs[0]["ENZO_API_TOKEN"] == token
    # What a command Enzo runs sees, even when its own environment holds the token.
    monkeypatch.setenv("ENZO_API_TOKEN", token)
    assert "ENZO_API_TOKEN" not in shell._env()


def test_enzo_web_opens_the_browser_with_a_one_time_link(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Reply:
        def raise_for_status(self) -> "Reply":
            return self

        def json(self) -> dict[str, str]:
            return {"code": "abc"}

    class Http:
        def post(self, path: str) -> Reply:
            assert path == "/auth/web-code"
            return Reply()

    @contextlib.contextmanager
    def client(_gateway: object) -> Iterator[Http]:
        yield Http()

    monkeypatch.setattr("enzo.cli._gateway_client", client)
    url = "http://127.0.0.1:8787"
    assert cli._web_address(launcher.Gateway(url, False, token="t")) == f"{url}/auth/web?code=abc"
    assert cli._web_address(launcher.Gateway(url, False)) == url


@pytest.mark.parametrize("opened", [True, False])
def test_enzo_web_shows_the_sign_in_link_when_no_browser_opens(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], *, opened: bool
) -> None:
    """Over SSH or in WSL nothing opens, and the page itself only says to run `enzo web`."""

    @contextlib.contextmanager
    def gateway(_dep: object) -> Iterator[launcher.Gateway]:
        yield launcher.Gateway("http://127.0.0.1:8787", started=False, token="t")

    def ctrl_c(_seconds: float) -> None:
        raise KeyboardInterrupt

    link = "http://127.0.0.1:8787/auth/web?code=abc"
    monkeypatch.setattr("enzo.cli.web_bundled", lambda: True)
    monkeypatch.setattr("enzo.cli._gateway", gateway)
    monkeypatch.setattr("enzo.cli._web_address", lambda _gateway: link)
    monkeypatch.setattr("enzo.cli.webbrowser.open", lambda _url: opened)
    monkeypatch.setattr("enzo.cli.time.sleep", ctrl_c)
    assert cli.main(["web"]) == 0
    said = capsys.readouterr().out
    assert (link in said) is not opened
    assert ("No browser opened here" in said) is not opened
