"""The release step that checks Enzo's Google sign-in and puts it in the package (ADR 0112)."""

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

SCRIPT = Path(__file__).parents[2] / ".github" / "release" / "pin_sign_in.py"
ID = "12-enzo.apps.googleusercontent.com"
SECRET = "GOCSPX-made-up-for-this-test"

#: What Google answered a made-up client on 2026-12-23.
WRONG = (
    401,
    json.dumps({"error": "invalid_client", "error_description": "The OAuth client was not found."}),
)
#: What Google answers a client it knows, for a code it never gave.
RIGHT = (400, json.dumps({"error": "invalid_grant", "error_description": "Malformed auth code."}))


class Google:
    """Google's token endpoint with canned replies, on a real local port."""

    def __init__(self) -> None:
        self.asked: list[dict[str, str]] = []
        #: The reply to the right secret, and to any other.
        self.right: tuple[int, str] = RIGHT
        self.wrong: tuple[int, str] = WRONG
        #: Close halfway through the reply's body, or before its first line.
        self.cut: str | None = None
        google = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                raw = self.rfile.read(int(self.headers["Content-Length"])).decode()
                form = {k: v[0] for k, v in parse_qs(raw).items()}
                google.asked.append(form)
                status, body = google.right if form["client_secret"] == SECRET else google.wrong
                if google.cut == "first line":
                    self.wfile.write(b"not http\r\n")
                    return
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body[: len(body) // 2 if google.cut else None].encode())

            def log_message(self, format: str, *args: Any) -> None:
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/token"


@pytest.fixture
def google() -> Iterator[Google]:
    fake = Google()
    thread = threading.Thread(target=fake.server.serve_forever, daemon=True)
    thread.start()
    yield fake
    fake.server.shutdown()
    fake.server.server_close()
    thread.join()


@pytest.fixture
def script(google: Google, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    spec = importlib.util.spec_from_file_location("pin_sign_in", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "TOKEN_URL", google.url)
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.setenv("ENZO_GOOGLE_CLIENT_ID", ID)
    monkeypatch.setenv("ENZO_GOOGLE_CLIENT_SECRET", SECRET)
    out = tmp_path / "server" / "src" / "enzo" / "_release.json"
    out.parent.mkdir(parents=True)
    out.write_text(json.dumps({"version": "9", "tui": {}}))
    monkeypatch.chdir(tmp_path)
    return module


def meta() -> dict[str, Any]:
    found = json.loads(Path("server/src/enzo/_release.json").read_text())
    assert isinstance(found, dict)
    return found


def stops(script: ModuleType, capsys: pytest.CaptureFixture[str]) -> str:
    """The release stops with a reason, nothing goes in the package, and no value is shown."""
    with pytest.raises(SystemExit) as stopped:
        script.main()
    said = str(stopped.value.code)
    assert stopped.value.code not in (None, 0)
    assert "google_client" not in meta()
    shown = capsys.readouterr()
    for text in (said, shown.out, shown.err):
        assert SECRET not in text
        assert ID not in text
    return said


def test_a_right_pair_goes_in_the_package_and_is_never_shown(
    script: ModuleType,
    google: Google,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("ENZO_GOOGLE_CLIENT_SECRET", f"{SECRET}\n")
    script.main()
    assert meta() == {
        "version": "9",
        "tui": {},
        "google_client": {"client_id": ID, "client_secret": SECRET},
    }
    shown = capsys.readouterr()
    assert SECRET not in shown.out + shown.err
    assert ID not in shown.out + shown.err
    # A made-up secret first, then the real one: always with a code nobody was given.
    assert [form["client_secret"] == SECRET for form in google.asked] == [False, True]
    assert {form["client_id"] for form in google.asked} == {ID}
    assert {form["code"] for form in google.asked} == {script.FAKE_CODE}


@pytest.mark.parametrize("missing", ["ENZO_GOOGLE_CLIENT_ID", "ENZO_GOOGLE_CLIENT_SECRET", None])
def test_a_missing_value_stops_the_release(
    script: ModuleType,
    google: Google,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    missing: str | None,
) -> None:
    names = [missing] if missing else ["ENZO_GOOGLE_CLIENT_ID", "ENZO_GOOGLE_CLIENT_SECRET"]
    for name in names:
        monkeypatch.setenv(name, "")
    said = stops(script, capsys)
    assert all(name in said for name in names)
    assert google.asked == []


def test_swapped_values_stop_the_release(
    script: ModuleType,
    google: Google,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("ENZO_GOOGLE_CLIENT_ID", SECRET)
    monkeypatch.setenv("ENZO_GOOGLE_CLIENT_SECRET", ID)
    stops(script, capsys)
    assert google.asked == []


def test_a_wrong_pair_stops_the_release(
    script: ModuleType, google: Google, capsys: pytest.CaptureFixture[str]
) -> None:
    google.right = WRONG
    assert "invalid_client" in stops(script, capsys)


@pytest.mark.parametrize(
    "reply",
    [
        (200, json.dumps({"access_token": "made-up"})),
        (400, json.dumps({"error": "invalid_request"})),
        (401, json.dumps({"error": "invalid_grant"})),
        (400, json.dumps({"error": f"see {SECRET}"})),
        (400, json.dumps(["invalid_grant"])),
        (400, "invalid_grant"),
        (503, ""),
    ],
)
def test_any_other_answer_stops_the_release(
    script: ModuleType,
    google: Google,
    capsys: pytest.CaptureFixture[str],
    reply: tuple[int, str],
) -> None:
    google.right = reply
    assert str(reply[0]) in stops(script, capsys)


def test_a_check_that_cannot_tell_a_wrong_secret_stops_the_release(
    script: ModuleType, google: Google, capsys: pytest.CaptureFixture[str]
) -> None:
    """If Google looked at the code before the secret, the right answer would prove nothing."""
    google.wrong = RIGHT
    assert "made-up secret" in stops(script, capsys)


@pytest.mark.parametrize("cut", ["body", "first line"])
def test_an_answer_cut_off_stops_the_release_cleanly(
    script: ModuleType, google: Google, capsys: pytest.CaptureFixture[str], cut: str
) -> None:
    google.cut = cut
    stops(script, capsys)


def test_no_answer_stops_the_release(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    with socket.socket() as closed:
        closed.bind(("127.0.0.1", 0))
        port = closed.getsockname()[1]
    monkeypatch.setattr(script, "TOKEN_URL", f"http://127.0.0.1:{port}/token")
    assert "could not ask Google" in stops(script, capsys)


def test_a_check_alone_writes_nothing(
    script: ModuleType, google: Google, capsys: pytest.CaptureFixture[str]
) -> None:
    script.main(["--check"])
    assert "google_client" not in meta()
    assert len(google.asked) == 2
    assert SECRET not in capsys.readouterr().out


def test_a_check_alone_stops_on_a_wrong_pair(
    script: ModuleType, google: Google, capsys: pytest.CaptureFixture[str]
) -> None:
    google.right = WRONG
    with pytest.raises(SystemExit, match="does not accept"):
        script.main(["--check"])


def test_an_unknown_argument_stops(script: ModuleType, google: Google) -> None:
    """Never a release's step by mistake: a typed-wrong check must not write the package."""
    with pytest.raises(SystemExit, match="usage"):
        script.main(["--chekc"])
    assert google.asked == []


def test_the_check_tag_can_never_release() -> None:
    """A tag that only checks (v0.0.0-signin-check…) must not reach the build, the GitHub release
    or PyPI, and its workflow may only read the code."""
    folder = SCRIPT.parents[1] / "workflows"
    release = yaml.safe_load((folder / "release.yml").read_text())
    check = yaml.safe_load((folder / "check-sign-in.yml").read_text())
    # YAML 1.1 reads the key `on` as true.
    assert release[True]["push"] == {"tags": ["v*", "!v0.0.0-signin-check*"]}
    assert check[True] == {"push": {"tags": ["v0.0.0-signin-check*"]}}
    assert check["permissions"] == {"contents": "read"}
    ((_, job),) = check["jobs"].items()
    assert "permissions" not in job
    assert job["environment"] == "release"
    steps = [step.get("uses", step.get("run")) for step in job["steps"]]
    assert [step.split("@")[0] for step in steps] == [
        "actions/checkout",
        "python3 .github/release/pin_sign_in.py --check",
        "python3 .github/release/pin_github_secret.py --check",
    ]
