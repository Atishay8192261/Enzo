"""The release step that checks the GitHub App's client secret and puts it in the package
(ADR 0127)."""

import importlib.util
import json
import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import ModuleType
from typing import Any
from urllib.parse import parse_qs

import pytest
import yaml  # type: ignore[import-untyped]

from enzo.accounts import shipped
from tests.fakes import fake_key

SCRIPT = Path(__file__).parents[2] / ".github" / "release" / "pin_github_secret.py"
SECRET = fake_key("github-app-secret")

#: The two answers GitHub's documents name. Not seen live yet: a cloud session can't reach the page.
WRONG = (200, json.dumps({"error": "incorrect_client_credentials", "error_description": "x"}))
RIGHT = (200, json.dumps({"error": "bad_verification_code", "error_description": "x"}))


class GitHub:
    """GitHub's token endpoint with canned replies, on a real local port."""

    def __init__(self) -> None:
        self.asked: list[dict[str, str]] = []
        self.accept: list[str | None] = []
        self.right: tuple[int, str] = RIGHT
        self.wrong: tuple[int, str] = WRONG
        self.cut: str | None = None
        github = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                raw = self.rfile.read(int(self.headers["Content-Length"])).decode()
                form = {k: v[0] for k, v in parse_qs(raw).items()}
                github.asked.append(form)
                github.accept.append(self.headers["Accept"])
                status, body = github.right if form["client_secret"] == SECRET else github.wrong
                if github.cut == "first line":
                    self.wfile.write(b"not http\r\n")
                    return
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body[: len(body) // 2 if github.cut else None].encode())

            def log_message(self, format: str, *args: Any) -> None:
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/token"


@pytest.fixture
def github() -> Iterator[GitHub]:
    fake = GitHub()
    thread = threading.Thread(target=fake.server.serve_forever, daemon=True)
    thread.start()
    yield fake
    fake.server.shutdown()
    fake.server.server_close()
    thread.join()


@pytest.fixture
def script(github: GitHub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    spec = importlib.util.spec_from_file_location("pin_github_secret", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "TOKEN_URL", github.url)
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.setenv("ENZO_GITHUB_CLIENT_SECRET", f"{SECRET}\n")
    out = tmp_path / "server" / "src" / "enzo" / "_release.json"
    out.parent.mkdir(parents=True)
    out.write_text(json.dumps({"version": "9", "google_client": {"client_id": "g"}}))
    monkeypatch.chdir(tmp_path)
    return module


def meta() -> dict[str, Any]:
    found = json.loads(Path("server/src/enzo/_release.json").read_text())
    assert isinstance(found, dict)
    return found


def stops(script: ModuleType, capsys: pytest.CaptureFixture[str]) -> str:
    """The release stops with a reason, nothing goes in the package, and the value isn't shown."""
    with pytest.raises(SystemExit) as stopped:
        script.main()
    said = str(stopped.value.code)
    assert stopped.value.code not in (None, 0)
    assert "github_client_secret" not in meta()
    shown = capsys.readouterr()
    for text in (said, shown.out, shown.err):
        assert SECRET not in text
    return said


def test_it_asks_about_the_app_enzo_ships(script: ModuleType) -> None:
    assert shipped.GITHUB_APP is not None
    assert shipped.GITHUB_APP.client_id == script.CLIENT_ID


def test_a_right_secret_goes_in_the_package_and_is_never_shown(
    script: ModuleType,
    github: GitHub,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    script.main()
    assert meta() == {
        "version": "9",
        "google_client": {"client_id": "g"},
        "github_client_secret": SECRET,
    }
    shown = capsys.readouterr()
    assert SECRET not in shown.out + shown.err
    assert [form["client_secret"] == SECRET for form in github.asked] == [False, True]
    assert {form["code"] for form in github.asked} == {script.FAKE_CODE}
    assert set(github.accept) == {"application/json"}  # GitHub answers in a form otherwise
    # And Enzo reads it from there.
    monkeypatch.setattr("enzo.tui.release_meta", meta)
    app = shipped.shipped_github()
    assert app is not None
    assert app.client_secret is not None
    assert app.client_secret.get_secret_value() == SECRET


@pytest.mark.parametrize("value", ["", "  ", "two words here to be sure", "short"])
def test_a_missing_or_broken_secret_stops_the_release(
    script: ModuleType,
    github: GitHub,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    value: str,
) -> None:
    monkeypatch.setenv("ENZO_GITHUB_CLIENT_SECRET", value)
    assert "ENZO_GITHUB_CLIENT_SECRET" in stops(script, capsys)
    assert github.asked == []


@pytest.mark.parametrize(
    "reply",
    [
        WRONG,
        (200, json.dumps({"access_token": "made-up"})),
        (200, json.dumps({"error": "redirect_uri_mismatch"})),
        (200, json.dumps({"error": f"see {SECRET}"})),
        (200, json.dumps(["bad_verification_code"])),
        (200, "error=bad_verification_code"),
        (404, json.dumps({"error": "bad_verification_code"})),
        (503, ""),
    ],
)
def test_any_other_answer_stops_the_release(
    script: ModuleType, github: GitHub, capsys: pytest.CaptureFixture[str], reply: tuple[int, str]
) -> None:
    github.right = reply
    assert str(reply[0]) in stops(script, capsys)


def test_a_check_that_cannot_tell_a_wrong_secret_stops_the_release(
    script: ModuleType, github: GitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    github.wrong = RIGHT
    assert "made-up secret" in stops(script, capsys)


@pytest.mark.parametrize("cut", ["body", "first line"])
def test_an_answer_cut_off_stops_the_release_cleanly(
    script: ModuleType, github: GitHub, capsys: pytest.CaptureFixture[str], cut: str
) -> None:
    github.cut = cut
    stops(script, capsys)


def test_no_answer_stops_the_release(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    with socket.socket() as closed:
        closed.bind(("127.0.0.1", 0))
        port = closed.getsockname()[1]
    monkeypatch.setattr(script, "TOKEN_URL", f"http://127.0.0.1:{port}/token")
    assert "could not ask GitHub" in stops(script, capsys)


def test_a_check_alone_writes_nothing(
    script: ModuleType, github: GitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    script.main(["--check"])
    assert "github_client_secret" not in meta()
    assert len(github.asked) == 2
    with pytest.raises(SystemExit, match="usage"):
        script.main(["--chekc"])
    github.right = WRONG
    with pytest.raises(SystemExit, match="does not accept"):
        script.main(["--check"])


def test_the_release_checks_it_on_tags_only_before_it_builds() -> None:
    folder = SCRIPT.parents[1] / "workflows"
    release = yaml.safe_load((folder / "release.yml").read_text())
    for job in release["jobs"].values():
        steps = job.get("steps", [])
        runs = [step.get("run", "") for step in steps]
        if "python3 .github/release/pin_github_secret.py" not in runs:
            continue
        at = runs.index("python3 .github/release/pin_github_secret.py")
        assert steps[at]["if"] == "github.ref_type == 'tag'"
        assert job["environment"]
        assert at < next(i for i, run in enumerate(runs) if run.startswith("uv build"))
        return
    pytest.fail("no job of the release checks the GitHub secret")
