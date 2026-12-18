"""The browser guard's address lookups (review of #257): a failed lookup blocks only that
request, is worded as such, and is not kept for the rest of the task."""

import ipaddress
import urllib.parse
from types import SimpleNamespace

import pytest

from enzo.browser import session as browser_session
from enzo.browser.session import Session, proxy_settings


async def test_a_failed_lookup_is_not_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    answers: list[set[ipaddress.IPv4Address] | None] = [None, set()]

    async def lookup(_host: str, _port: int) -> set[ipaddress.IPv4Address] | None:
        return answers.pop(0)

    monkeypatch.setattr(browser_session, "private_addresses", lookup)
    monkeypatch.setattr(browser_session, "proxied", lambda _h: False)
    fake = SimpleNamespace(_private={})
    fake._lookup = lambda url: Session._lookup(fake, url)  # type: ignore[arg-type]
    first = await Session._closed_to_pages(fake, "https://cdn.example/a.js")  # type: ignore[arg-type]
    assert first == "Enzo could not find its address"
    # The next request looks again: one timeout does not close the site for the task.
    assert await Session._closed_to_pages(fake, "https://cdn.example/b.js") is None  # type: ignore[arg-type]
    assert answers == []


def test_the_proxy_in_the_environment_reaches_the_browser(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("http_proxy", "https_proxy", "no_proxy", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY"):
        monkeypatch.delenv(name, raising=False)
    assert proxy_settings() is None
    quoted = "a%40b"  # an @ in the proxy's login, written as the URL has it
    monkeypatch.setenv("HTTPS_PROXY", f"http://me:{quoted}@proxy.example:3128")
    monkeypatch.setenv("NO_PROXY", "localhost,127.0.0.1")
    settings = proxy_settings()
    assert settings is not None
    assert settings["server"] == "http://proxy.example:3128"
    assert settings.get("username") == "me"
    assert settings.get("password") == urllib.parse.unquote(quoted)
    assert settings.get("bypass") == "localhost,127.0.0.1"
