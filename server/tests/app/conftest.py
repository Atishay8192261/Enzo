"""The whole app as a user has it: the installed gateway's own command, its built web app, and a
real browser. Only the model is a stand-in (``model.py``).

It needs the web app in the package, as a release has it::

    pnpm --filter @enzo/web build && cp -r clients/web/dist server/src/enzo/webapp

and is skipped without it. CI sets ``ENZO_APP_TESTS=1``: there, anything missing is a failure.
"""

import base64
import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

import httpx2
import pytest
from alembic import command
from playwright.sync_api import Browser, Page, Response, ViewportSize, sync_playwright

from enzo.browser.session import find_browser
from tests.app import gemini, model
from tests.fakes import fake_key
from tests.pg import alembic_config, create_database, drop_database
from tests.schedule.test_delivery import free_port

PHONE: ViewportSize = {"width": 390, "height": 844}
SMALL_PHONE: ViewportSize = {"width": 320, "height": 640}
DESKTOP: ViewportSize = {"width": 1440, "height": 900}


def _need(what: str) -> None:
    if os.environ.get("ENZO_APP_TESTS"):
        pytest.fail(what)
    pytest.skip(what)


@dataclass
class Enzo:
    """A running Enzo, and the user's own access to it."""

    url: str
    token: str

    def http(self) -> httpx2.Client:
        return httpx2.Client(
            base_url=self.url,
            headers={"Authorization": f"Bearer {self.token}"},
            timeout=30,
            trust_env=False,
        )

    def say(self, text: str, chat: str | None = None) -> str:
        """Send ``text`` and wait for the reply; the chat's id."""
        with self.http() as http:
            if chat is None:
                chat = str(http.post("/conversations", json={}).raise_for_status().json()["id"])
            http.post(
                f"/conversations/{chat}/turns",
                json={"message": text, "timezone": "America/Los_Angeles"},
            ).raise_for_status()
            return chat


@pytest.fixture(scope="session")
def enzo(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Enzo]:
    if not (resources.files("enzo") / "webapp" / "index.html").is_file():
        _need("the web app is not built into the package (see tests/app/conftest.py)")
    with running_enzo(
        tmp_path_factory.mktemp("home"), [sys.executable, "-m", "enzo.cli", "serve"]
    ) as running:
        yield running


@contextmanager
def running_enzo(home: Path, serve: Sequence[str], **more: str) -> Iterator[Enzo]:
    """An Enzo of its own, started with ``serve`` and ``more`` in its environment."""
    port = free_port()
    # In a thread: these run an event loop of their own, and an open browser has one here already.
    aside = ThreadPoolExecutor(1)
    name, url = aside.submit(create_database).result()
    aside.submit(command.upgrade, alembic_config(url), "head").result()
    with model.serve() as provider, gemini.serve() as google:
        brains = home / "brains.toml"
        shipped = (resources.files("enzo") / "brain" / "brains.toml").read_text()
        key = 'api_key_env = "OPENAI_API_KEY"\n'
        text = shipped.replace(key, f'{key}base_url = "{provider}"\n')
        key = 'api_key_env = "GEMINI_API_KEY"\n'
        brains.write_text(text.replace(key, f'{key}base_url = "{google}"\n'))
        kept = {k: v for k, v in os.environ.items() if not k.startswith(("ENZO_", "XDG_"))}
        env = {
            **kept,
            "HOME": str(home),
            "ENZO_CONFIG_DIR": str(home / "config"),
            "ENZO_WORKSPACE_DIR": str(home / "Enzo"),
            "ENZO_PORT": str(port),
            "ENZO_DATABASE_URL": url,
            "ENZO_BRAINS_CONFIG": str(brains),
            "ENZO_VAULT_KEY": base64.b64encode(bytes(32)).decode(),
            "ENZO_EMBEDDINGS": "off",
            "ENZO_UPDATE_CHECK": "off",
            "ENZO_NOTIFY": "0",
            **more,
        }
        log = (home / "gateway.log").open("wb")
        gateway = subprocess.Popen(serve, env=env, stdout=log, stderr=log)  # noqa: S603
        try:
            running = Enzo(f"http://127.0.0.1:{port}", _token(gateway, home, port))
            with running.http() as http:
                http.put(
                    "/connections/openai", json={"api_key": fake_key("openai")}
                ).raise_for_status()
                http.post("/setup/done").raise_for_status()
            yield running
        finally:
            gateway.terminate()
            gateway.wait(30)
            log.close()
            aside.submit(drop_database, name).result()
            aside.shutdown()


def _token(gateway: subprocess.Popen[bytes], home: Path, port: int) -> str:
    for _ in range(600):
        if gateway.poll() is not None:
            break
        try:
            httpx2.get(f"http://127.0.0.1:{port}/healthz", trust_env=False).raise_for_status()
            return (home / ".local/state/enzo/gateway-token").read_text().strip()
        except (httpx2.HTTPError, OSError):
            time.sleep(0.1)
    raise AssertionError((home / "gateway.log").read_text()[-3000:])


@pytest.fixture(scope="session")
def chrome() -> Iterator[Browser]:
    path = os.environ.get("ENZO_BROWSER_PATH")
    found = find_browser(Path(path) if path else None)
    if found is None:
        _need("no Chrome, Edge or Chromium installed")
        raise AssertionError
    with sync_playwright() as pw:
        # Chrome's sandbox is Chrome's own: CI runners cannot always make one.
        browser = pw.chromium.launch(executable_path=found.executable, chromium_sandbox=False)
        yield browser
        browser.close()


@dataclass
class Seen:
    """What went wrong in the page, as its console and the network tell it."""

    problems: list[str] = field(default_factory=list)

    def watch(self, page: Page) -> None:
        page.on("pageerror", lambda e: self.problems.append(f"page error: {e}"))
        page.on(
            "console",
            lambda m: self.problems.append(f"console: {m.text}") if m.type == "error" else None,
        )
        page.on("response", self._answered)

    def _answered(self, response: Response) -> None:
        if response.status >= 400:
            self.problems.append(f"HTTP {response.status}: {response.url}")


type Open = Callable[[ViewportSize], Page]


@pytest.fixture
def open_enzo(enzo: Enzo, chrome: Browser) -> Iterator[Open]:
    """Open the web app signed in, as ``enzo web`` does. The test fails if the page logged an
    error or a request failed, whatever else it checked."""
    contexts = []
    seen = Seen()

    def open_(size: ViewportSize, **more: Any) -> Page:
        context = chrome.new_context(
            viewport=size,
            reduced_motion="reduce",
            timezone_id="America/Los_Angeles",
            locale="en-US",
            **more,
        )
        contexts.append(context)
        page = context.new_page()
        page.set_default_timeout(10_000)
        seen.watch(page)
        with enzo.http() as http:
            code = http.post("/auth/web-code").raise_for_status().json()["code"]
        page.goto(f"{enzo.url}/auth/web?code={code}")
        page.get_by_role("button", name="Settings", exact=True).wait_for()
        return page

    yield open_
    for context in contexts:
        context.close()
    assert seen.problems == []
