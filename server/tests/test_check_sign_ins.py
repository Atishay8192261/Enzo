"""The sign-in check tells a real sign-in page from an error page, also when both answer HTTP 200
(Linear and Sentry answered 200 in the first real run). Fake services only: the script itself
registers Enzo at real ones, so no test runs it."""

import importlib.util
from pathlib import Path
from types import ModuleType

import httpx2
import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "check_sign_ins.py"
URL = "https://auth.example/authorize?client_id=c1&state=s3cret"


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_sign_ins", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def ask(answer: httpx2.Response) -> tuple[bool | None, str]:
    transport = httpx2.MockTransport(lambda _request: answer)
    ok, said = await load().page(URL, transport)
    assert "s3cret" not in said
    return ok, said


def html(title: str, body: str, status: int = 200) -> httpx2.Response:
    page = f"<!doctype html><html><head><title>{title}</title></head><body>{body}</body></html>"
    return httpx2.Response(status, html=page)


@pytest.mark.parametrize(
    ("title", "body"),
    [
        ("Linear", "<h1>Enzo wants to access your workspace</h1><button>Allow</button>"),
        ("Sentry MCP", "<h2>Enzo is requesting access</h2><p>Approve to continue</p>"),
        ("Log in", "<div id=root></div>"),
        ("Example", '<form><input type="submit" value="Authorize"></form>'),
    ],
)
async def test_a_page_that_asks_to_sign_in_or_allow_is_ok(title: str, body: str) -> None:
    ok, said = await ask(html(title, body))
    assert ok is True, said
    assert f"“{title}”" in said


@pytest.mark.parametrize(
    ("title", "body"),
    [
        ("Error", "<p>Log in again</p>"),
        ("Linear", "<h1>Invalid redirect URI</h1><a href='/login'>Log in</a>"),
        ("Something went wrong", "<button>Continue with Google</button>"),
        ("Page not found", "<a>Sign in</a>"),
    ],
)
async def test_an_error_page_with_http_200_fails(title: str, body: str) -> None:
    ok, said = await ask(html(title, body))
    assert ok is False, said
    assert "an error page" in said


@pytest.mark.parametrize(
    "body",
    [
        "<div id=root></div><script>const words = 'Sign in or allow'; // error</script>",
        "<p>Welcome</p>",
    ],
)
async def test_a_page_that_does_not_say_what_it_is_is_never_ok(body: str) -> None:
    ok, said = await ask(html("Example", body))
    assert ok is None, said
    assert "Open it by hand" in said


async def test_redirects_refusals_and_json_are_read_as_before() -> None:
    onward = httpx2.Response(302, headers={"location": "https://auth.example/login?next=x"})
    assert (await ask(onward))[0] is True
    back = httpx2.Response(302, headers={"location": "http://127.0.0.1:8787/x?error=access_denied"})
    assert await ask(back) == (
        False,
        "auth.example: the sign-in page refused Enzo (access_denied)",
    )
    assert (await ask(html("Sign in", "", 400)))[0] is False
    assert (await ask(httpx2.Response(200, json={"error": "invalid_client"})))[0] is False


async def test_a_services_words_are_printed_safely() -> None:
    _, said = await ask(html("Hi\x1b[31m\n" + "x" * 500, "<p>Welcome</p>"))
    assert "\x1b" not in said
    assert "\n" not in said
    assert len(said) < 250


async def test_one_that_cannot_be_told_apart_is_not_a_pass(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    script = load()
    answers = {"a": (True, "fine"), "b": (None, "unclear")}

    async def try_one(name: str, _url: str) -> tuple[bool | None, str]:
        return answers[name]

    monkeypatch.setattr(script, "try_one", try_one)
    assert await script.main(["a=https://a.example"]) == 0
    assert await script.main(["a=https://a.example", "b=https://b.example"]) == 1
    assert "?    b" in capsys.readouterr().out
