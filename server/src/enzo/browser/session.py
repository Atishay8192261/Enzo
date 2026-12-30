"""A real browser that Enzo drives, one task at a time, in its own profile (ADR 0027).

- **Which browser:** the user's installed Google Chrome (or Microsoft Edge, or Chromium), found on
  disk and driven with Playwright; ``ENZO_BROWSER_PATH`` names another. No browser is downloaded.
- **Its own profile** in Enzo's data folder, with the password manager and autofill switched off,
  so Enzo never types a saved password or card. The user's own logged-in profile is never used.
- **Sites:** the task's approved sites only. Leaving them is blocked in the page and asks the
  user; requests into the user's private network are blocked unless the task names that address.
- **Lifetime:** a task lives as long as its turn. It closes when the turn ends, when the user stops
  it (Esc), when the gateway shuts down, and leftovers from a crash are closed at the next start.
  A task waiting for the user's approval keeps its page open for ``IDLE_CLOSE_S``, and so does a
  page that asks for something only the user types (a password, a card, a one-time code), so
  they can take control of it whatever the reply said (ADR 0111).
"""

import asyncio
import contextlib
import hashlib
import io
import json
import logging
import math
import os
import re
import secrets
import sys
import time
import urllib.parse
import urllib.request
import uuid
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urljoin, urlsplit

import psutil
from PIL import Image, ImageDraw
from playwright.async_api import (
    APIResponse,
    BrowserContext,
    Dialog,
    Download,
    FileChooser,
    FloatRect,
    Frame,
    Locator,
    Page,
    Playwright,
    ProxySettings,
    Request,
    Route,
    WebSocketRoute,
    async_playwright,
)
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from pydantic import BaseModel

from enzo.browser.control import (
    FRAME_GAP_S,
    KEYS,
    Back,
    Click,
    Clock,
    Control,
    ControlError,
    Input,
    Key,
    Scroll,
    TooSoonError,
    TypeText,
    span_words,
)
from enzo.browser.rules import (
    ELEMENT_JS,
    FIELD_JS,
    Element,
    Field,
    click_risk,
    looks_like_card,
    masked,
    secret_kind,
    type_risk,
)
from enzo.browser.sites import allowed, host_words, site_of
from enzo.context import BrowserInUse, notify
from enzo.paths import private_dir
from enzo.schedule.notify import Notify, silent
from enzo.tools.registry import ToolStoppedError, plain_words
from enzo.tools.web import private_addresses, proxied

log = logging.getLogger("enzo.browser")

#: A task waiting for the user's yes keeps its page this long, then closes.
IDLE_CLOSE_S = 600.0
#: Said to a chat whose kept page gave way to another chat's task (see ``Browsers._make_room``).
GAVE_WAY = (
    "Enzo closed this page because another chat needed the browser before you took control. "
    "Ask Enzo to open it again."
)
#: The notification when a task stops for the user's yes (#87).
WAITING = "Enzo is waiting for your OK"
ACTION_TIMEOUT_MS = 15_000
NAVIGATION_TIMEOUT_MS = 30_000
#: Redirects one visit may follow (browsers stop at 20; real sites need a handful).
MAX_HOPS = 10
#: After a step, wait this long at most for the page to finish loading what it started.
SETTLE_MS = 2_000
#: A ref that does not exist fails this fast, instead of after the action timeout.
FIND_TIMEOUT_MS = 2_000
DEFAULT_CHARS = 10_000
#: The user's live view (ADR 0099): the shortest time between two pictures, the same after a
#: picture that is the same as the one before (a page that stands still costs little), and how
#: long one picture may take.
LOOK_GAP_S = 0.1
STILL_GAP_S = 0.3
LOOK_TIMEOUT_S = 3.0
#: A picture takes about 50 ms, but one that meets a page change may never come.
SHOT_TIMEOUT_MS = 1_000
JPEG_QUALITY = 60
#: Pictures taken before giving up on a page whose secret boxes never stand still, and how long a
#: box that was just there is looked for.
MASK_TRIES = 5
BOX_TIMEOUT_MS = 250
#: Fields read per page to hide secrets; values of fields beyond this are hidden unread.
MAX_FIELDS = 120

_FIELD_LINE = re.compile(
    r"^(?P<head>\s*- (?P<role>textbox|searchbox|spinbutton|combobox)\b[^\n]*?"
    r"\[ref=(?P<ref>[A-Za-z0-9]+)\][^:\n]*?)(?P<value>: .*)?$"
)
_CARD_TEXT = re.compile(r"\b\d(?:[ -]?\d){12,18}\b")
_KIND_WORDS = {"password": "password field", "card": "card field", "code": "one-time code field"}


class BrowserToolError(Exception):
    """A browser step that could not be done, in plain words for the brain to relay or fix."""


class PageView(BaseModel):
    """What the brain sees after each step: the page as an accessibility snapshot.

    ``page`` lists the page's elements with references like ``[ref=e5]``: steps act on a ref.
    Passwords, card numbers and one-time codes are never shown, only that a field holds one.
    """

    site: str
    url: str
    title: str
    page: str
    truncated: bool
    #: What happened along the way: a visit that was blocked, a dialog the page showed.
    notes: list[str] = []


@dataclass(frozen=True, slots=True)
class Launch:
    """The browser to drive: an executable found on disk, or Playwright's own Chromium."""

    label: str
    executable: Path | None


def find_browser(explicit: Path | None = None) -> Launch | None:
    """The browser Enzo will drive, or None when none is installed where Enzo looks."""
    if explicit is not None:
        return Launch("the browser in ENZO_BROWSER_PATH", explicit) if explicit.exists() else None
    for label, path in _candidates():
        if path.exists():
            return Launch(label, path)
    return None


def _candidates() -> Iterator[tuple[str, Path]]:
    if sys.platform == "darwin":
        for root in (Path("/Applications"), Path.home() / "Applications"):
            yield "Google Chrome", root / "Google Chrome.app/Contents/MacOS/Google Chrome"
            yield "Microsoft Edge", root / "Microsoft Edge.app/Contents/MacOS/Microsoft Edge"
            yield "Chromium", root / "Chromium.app/Contents/MacOS/Chromium"
        return
    yield "Google Chrome", Path("/opt/google/chrome/chrome")
    yield "Microsoft Edge", Path("/opt/microsoft/msedge/msedge")
    yield "Chromium", Path("/usr/bin/chromium")
    yield "Chromium", Path("/usr/bin/chromium-browser")


def has_display() -> bool:
    """A window can be shown: a Mac, or Linux with a desktop session."""
    return sys.platform == "darwin" or bool(
        os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    )


#: Chrome preferences for Enzo's profile: never offer, save or fill passwords, cards or addresses.
PROFILE_PREFS: dict[str, Any] = {
    "credentials_enable_service": False,
    "profile": {"password_manager_enabled": False},
    "autofill": {"profile_enabled": False, "credit_card_enabled": False},
}


def prepare_profile(profile: Path) -> None:
    """Create the profile (user-only) and switch Chrome's password manager and autofill off."""
    prefs = private_dir(profile / "Default") / "Preferences"
    try:
        current = json.loads(prefs.read_text(encoding="utf-8")) if prefs.exists() else {}
    except (OSError, ValueError):
        current = {}  # Chrome rewrites a broken file; ours starts it over
    prefs.write_text(json.dumps(_merge(current, PROFILE_PREFS)), encoding="utf-8")
    private_dir(profile)


def _merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in over.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


@dataclass(eq=False)
class Session:
    """One browser task for one chat: its approved sites, the open page, and what happened."""

    conversation: uuid.UUID
    task: str
    sites: list[str]
    context: BrowserContext
    page: Page
    own_port: int | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    notes: list[str] = field(default_factory=list)
    closed: bool = False
    #: Closed because the user stopped it (Esc): a step cut off by that is "stopped".
    stopped: bool = False
    #: Pins are hashed with this, so a pin never shows what a form holds.
    salt: bytes = field(default_factory=lambda: secrets.token_bytes(16))
    _private: dict[str, bool] = field(default_factory=dict)
    #: Redirects the guard checked and left for ``settle`` to visit, per frame: (address, hops
    #: so far). Cleared when a new step starts, so a step never follows an older step's hop.
    _next_hops: "dict[Frame, tuple[str, int]]" = field(default_factory=dict)
    #: Redirects followed in a row, per frame (a frame's normal answer resets only its own).
    _hops: "dict[Frame, int]" = field(default_factory=dict)
    #: Page visits whose answer the guard is still fetching: ``settle`` waits for them, so a
    #: click's redirect is followed in that step, not missed or left for the next one.
    _fetching: int = 0
    _fetched: asyncio.Event = field(default_factory=asyncio.Event)
    #: The user's control of this browser, while they have it (ADR 0111).
    control: Control | None = None
    #: What the brain was told the last time the user handed control back.
    handed_back: str | None = None
    #: Kept open after its turn only because the page asks for something the user types (a
    #: password, a card, a code): another chat's task closes it unless the user took control.
    kept_for_user: bool = False
    clock: Clock = field(default_factory=Clock)
    #: The live view's picture being taken now: windows that ask meanwhile share it.
    _looking: "asyncio.Task[bytes] | None" = None
    _next_look: float = 0.0
    _last_look: str = ""

    @property
    def site(self) -> str:
        return host_words(self.page.url)

    def allow(self, site: str) -> None:
        """Add a site the user approved during the task (they said yes to going there)."""
        if site not in self.sites:
            self.sites.append(site)

    def note(self, text: str) -> None:
        if text not in self.notes:
            self.notes.append(text)

    # -- the user's own control (ADR 0111) ----------------------------------------------------

    def controller(self) -> Control | None:
        """The user's control now, ended first if it timed out."""
        held = self.control
        if held is not None and held.expired(self.clock.now()):
            self.end_control("it timed out")
            return None
        return held

    def take_control(self) -> Control:
        self.require_open()
        if self.controller() is not None:
            msg = "you already have control of this browser in another window: hand it back first"
            raise ControlError(msg)
        now = self.clock.now()
        self.control = Control(started=now, started_at=self.clock.wall(), last_input=now)
        log.info("browser.control_taken")
        return self.control

    def end_control(self, why: str) -> bool:
        """Control ends: the brain is told only when it was held, never what was seen or typed."""
        held, self.control = self.control, None
        if held is None:
            return False
        self.handed_back = span_words(held.started_at, self.clock.wall(), why)
        self.note(self.handed_back)
        log.info("browser.control_ended", extra={"why": why})
        return True

    def held_by(self, control_id: str) -> Control:
        held = self.controller()
        if held is None or not secrets.compare_digest(held.id.encode(), control_id.encode()):
            msg = "you do not have control of this browser now: take control again"
            raise ControlError(msg)
        return held

    def refuse_if_controlled(self) -> None:
        """Enzo's own steps wait while the user has control."""
        if self.controller() is not None:
            msg = (
                "the user has control of the browser right now; wait until they hand it back, "
                "then look at the page again"
            )
            raise BrowserToolError(msg)

    async def frame(self, control_id: str) -> bytes:
        """The page as the user in control sees it: the preview's picture, secret fields blacked
        out, approved sites only (ADR 0099), at most every ``FRAME_GAP_S``."""
        held = self.held_by(control_id)
        now = self.clock.now()
        if now - held.last_frame < FRAME_GAP_S:
            msg = "too fast: ask for the next picture in a moment"
            raise TooSoonError(msg)
        held.last_frame = now
        return await self._live_picture()

    async def user_input(self, event: Input) -> None:
        """One click, key, piece of text or scroll from the user, on an approved page only."""
        held = self.held_by(event.control)
        if not isinstance(event, Back) and not self.on_allowed_page():
            msg = f"the page is on {self.site}, which is not an approved site: go back first"
            raise ControlError(msg)
        page = self.page
        try:
            match event:
                case Click(x=x, y=y, count=count):
                    await self._inside(x, y)
                    await page.mouse.click(x, y, click_count=count)
                case TypeText(text=text):
                    await page.keyboard.type(text)
                case Key(key=key):
                    if key not in KEYS:
                        msg = f"{plain_words(key, 20)} is not a key you can press here"
                        raise ControlError(msg)
                    await page.keyboard.press(key)
                case Scroll(x=x, y=y, dx=dx, dy=dy):
                    await self._inside(x, y)
                    await page.mouse.move(x, y)
                    await page.mouse.wheel(dx, dy)
                case Back():
                    await page.go_back(timeout=NAVIGATION_TIMEOUT_MS)
        except PlaywrightError as exc:
            msg = "that did not reach the page; look at it and try again"
            raise ControlError(msg) from exc
        held.last_input = self.clock.now()

    async def _inside(self, x: float, y: float) -> None:
        width, height = await self.page.evaluate("[innerWidth, innerHeight]")
        if x >= width or y >= height:
            msg = "that point is outside the page"
            raise ControlError(msg)

    # -- what the page is and what a step would do ------------------------------------------

    def on_allowed_page(self) -> bool:
        url = self.page.url
        return url == "about:blank" or allowed(url, self.sites)

    async def inspect(self, ref: str) -> Element:
        """What the page says about the element ``ref`` points at (for gates and pins)."""
        self.require_open()
        if not self.on_allowed_page():
            msg = f"the page is on {self.site}, which is not an approved site; open one first"
            raise BrowserToolError(msg)
        try:
            data = await self.page.locator(f"aria-ref={ref}").evaluate(
                ELEMENT_JS, timeout=FIND_TIMEOUT_MS
            )
        except PlaywrightError as exc:
            raise self.failed(exc, f"there is no element {ref} on the page now") from exc
        return Element.model_validate(data)

    def pin(self, element: Element, *, form: bool, skip: Field | None = None) -> str:
        """What a step was checked against: the element, its page and, for a submit, the form's
        exact content. The step runs only if the page still matches (§12.3: changed content asks
        again). Hashed with a per-task salt: a pin never shows what a form holds."""
        target = element.model_dump(exclude={"form_fields", "field"})
        target["page_url"] = target["page_url"].split("#", 1)[0]
        if element.field is not None:
            target["field"] = element.field.model_dump(exclude={"value"})
        if form:
            target["form"] = [f.model_dump() for f in element.form_fields if f != skip]
        raw = json.dumps(target, sort_keys=True).encode()
        return hashlib.sha256(self.salt + raw).hexdigest()[:24]

    def click_pin(self, element: Element) -> str:
        """A click that asks first is pinned with its form's content; a plain one is not, so
        filling a field and then clicking "Add to cart" never needs a second look."""
        return self.pin(element, form=element.submits and click_risk(element) is not None)

    def type_pin(self, element: Element, text: str, *, submit: bool) -> str:
        risky = submit and type_risk(element, text, submit=True) is not None
        return self.pin(element, form=risky, skip=element.field)

    async def check_pin(self, ref: str, pin: str | None, pin_of: Callable[[Element], str]) -> None:
        """Refuse a step whose element or form changed since it was checked (or approved)."""
        current = await self.inspect(ref)
        if pin is None or pin != pin_of(current):
            msg = (
                "the page changed since this step was checked, so it was not done; "
                "look at the page again and retry"
            )
            raise BrowserToolError(msg)

    # -- acting -------------------------------------------------------------------------------

    async def goto(self, url: str) -> None:
        self.require_open()
        self._next_hops.clear()
        try:
            await self.page.goto(url, wait_until="domcontentloaded", timeout=NAVIGATION_TIMEOUT_MS)
        except PlaywrightError as exc:
            if self.closed:
                raise self.ended() from exc
            if "ERR_BLOCKED_BY_CLIENT" in str(exc) or "net::ERR_ABORTED" in str(exc):
                await self.settle()  # the guard blocked it and left a note
                return
            raise self.failed(exc, f"could not open {host_words(url)}") from exc

    async def act(self, step: Callable[[], Awaitable[None]], what: str) -> None:
        """Run one step on the page, then wait for what it started to load."""
        self.require_open()
        self._next_hops.clear()
        try:
            await step()
        except PlaywrightError as exc:
            raise self.failed(exc, what) from exc
        await self.settle()

    async def settle(self) -> None:
        for _ in range(MAX_HOPS):
            await self._follow_hops()
            with contextlib.suppress(PlaywrightError):
                await self.page.wait_for_load_state(
                    "domcontentloaded", timeout=NAVIGATION_TIMEOUT_MS
                )
            with contextlib.suppress(PlaywrightError):
                await self.page.wait_for_load_state("networkidle", timeout=SETTLE_MS)
            # A redirect that reached the guard only while the page was settling (a slow
            # answer to a click) is followed in this step too.
            if not (self._next_hops or self._fetching):
                break
        if self.page.url.startswith("chrome-error://"):
            # A blocked visit (or one that failed) leaves Chrome's error page: go back to the
            # page before it, so the next step starts from a real page.
            if not any(n.startswith("Blocked going to") for n in self.notes):
                self.note("The next page did not load; Enzo went back to the page before.")
            with contextlib.suppress(PlaywrightError):
                await self.page.go_back(wait_until="domcontentloaded")

    async def view(self, max_chars: int = DEFAULT_CHARS) -> PageView:
        """The page as the brain sees it, with secrets hidden and big pages cut (§5.2)."""
        self.require_open()
        notify(BrowserInUse(self.site))
        notes, self.notes = self.notes, []
        url = self.page.url
        if not self.on_allowed_page():
            notes.append(
                f"The page went to {self.site}, which is not one of the approved sites, so Enzo "
                "did not read it. Open an approved page, or ask to go there."
            )
            return PageView(
                site=self.site, url=url, title="", page="", truncated=False, notes=notes
            )
        try:
            raw = await self.page.aria_snapshot(mode="ai", timeout=ACTION_TIMEOUT_MS)
            title = await self.page.title()
        except PlaywrightError as exc:
            raise self.failed(exc, "could not read the page") from exc
        text = hide_card_numbers(await self._hide_secrets(raw))
        cut = len(text) > max_chars
        if cut:
            text = text[: text.rfind("\n", 0, max_chars) + 1 or max_chars]
            notes.append("The page is long and was cut: read more with a larger max_chars.")
        return PageView(site=self.site, url=url, title=title, page=text, truncated=cut, notes=notes)

    async def screenshot(self) -> bytes:
        """The visible part of the page as PNG, with password, card and one-time-code fields
        blacked out (§12.5). Only on an approved site, like ``view``."""
        self._require_approved_page()
        notify(BrowserInUse(self.site))
        return await self._picture(lambda p: p.screenshot(type="png", timeout=ACTION_TIMEOUT_MS))

    async def look(self) -> bytes:
        """The user's live view (ADR 0099): the page as it is now, also while a step runs. Asking
        again at once is fine: the next picture is taken when it is due, and windows that ask
        together get the same one. Nothing runs when nobody asks, and no picture is kept."""
        if self._looking is None:
            self._looking = asyncio.create_task(self._take_look())
        return await asyncio.shield(self._looking)

    async def _take_look(self) -> bytes:
        try:
            await asyncio.sleep(self._next_look - time.monotonic())
            self._next_look = time.monotonic() + LOOK_GAP_S
            async with asyncio.timeout(LOOK_TIMEOUT_S):
                picture = await self._live_picture()
            seen = hashlib.sha256(picture).hexdigest()
            if seen == self._last_look:
                self._next_look += STILL_GAP_S - LOOK_GAP_S
            self._last_look = seen
            return picture
        except TimeoutError as exc:
            msg = "the page did not answer in time"
            raise BrowserToolError(msg) from exc
        finally:
            self._looking = None

    async def _live_picture(self) -> bytes:
        """What the user sees of the page. JPEG: a PNG takes four times as long and slows Enzo's
        steps. CSS pixels, so a point on the picture is the same point for ``page.mouse`` on a
        high-density screen too."""
        if self.page.url == "about:blank":
            msg = "the page is still opening"  # not a white picture of nothing
            raise BrowserToolError(msg)
        return await self._picture(
            lambda p: p.screenshot(
                type="jpeg", quality=JPEG_QUALITY, scale="css", timeout=SHOT_TIMEOUT_MS
            )
        )

    async def _picture(self, take: Callable[[Page], Awaitable[bytes]]) -> bytes:
        """The visible part of the page, its secret boxes blacked out here and not in the page, so
        they never flash in the user's own window. The page may change while the picture is taken:
        one counts only when the boxes were in the same places before and after it."""
        self._require_approved_page()
        page = self.page
        try:
            before = await _secret_boxes(page)
            for _ in range(MASK_TRIES):
                shot = await take(page)
                after = await _secret_boxes(page)
                self._require_approved_page()
                if after is not None and before == after:
                    if not after:
                        return shot
                    width = await page.evaluate("innerWidth")
                    return await asyncio.to_thread(_black_out, shot, after, width)
                before = after
        except PlaywrightError as exc:
            raise self.failed(exc, "could not take a screenshot of the page") from exc
        msg = "the page is changing too fast to take a picture of it; try again in a moment"
        raise BrowserToolError(msg)

    def _require_approved_page(self) -> None:
        self.require_open()
        if not self.on_allowed_page():
            msg = f"the page is on {self.site}, which is not an approved site; open one first"
            raise BrowserToolError(msg)

    async def asks_for_a_secret(self) -> bool:
        """The page has a password, card or one-time-code field: a step only the user does.
        False when the page is not an approved one or cannot be read."""
        if self.closed or not self.on_allowed_page():
            return False
        try:
            return bool(await _secret_fields(self.page.main_frame))
        except PlaywrightError:
            return False

    async def _hide_secrets(self, snapshot: str) -> str:
        """Each field's value is shown only if it is not a password, card or one-time code; a
        field that cannot be read is shown without its value."""
        lines = snapshot.split("\n")
        found = [(i, m) for i, line in enumerate(lines) if (m := _FIELD_LINE.match(line))]
        kinds = await asyncio.gather(
            *(self._field(m["ref"]) for _, m in found[:MAX_FIELDS]),
            return_exceptions=True,
        )
        for n, (i, m) in enumerate(found):
            got = kinds[n] if n < len(kinds) else None
            if isinstance(got, BaseException) or got is None:
                if m["value"]:
                    lines[i] = f"{m['head']}: (value not shown)"
                continue
            kind, value = got
            if kind is not None:
                lines[i] = f"{m['head']} [{_KIND_WORDS[kind]}]: {masked(kind, value)}"
        return "\n".join(lines)

    async def _field(self, ref: str) -> tuple[Literal["password", "card", "code"] | None, str]:
        data = await self.page.locator(f"aria-ref={ref}").evaluate(
            FIELD_JS, timeout=FIND_TIMEOUT_MS
        )
        found = Field.model_validate(data)
        return secret_kind(found), found.value

    # -- guards -------------------------------------------------------------------------------

    async def guard(self, route: Route) -> None:
        """Every request the page makes: no leaving the approved sites in the main window, and
        nothing into the user's private network unless the task names that address. A check
        that fails blocks the request (fail closed)."""
        try:
            await self._guard(route)
        except Exception:
            log.exception("browser.guard failed")
            await _abort(route)

    async def _guard(self, route: Route) -> None:
        request = route.request
        url = request.url
        if self.closed:
            await _abort(route)
            return
        if await self._is_own_gateway(url):
            self.note("Blocked a request to Enzo itself: pages never reach Enzo's own gateway.")
            await _abort(route)
            return
        if _top_navigation(request) and not allowed(url, self.sites):
            self.note(
                f"Blocked going to {host_words(url)}: it is not one of the sites approved for "
                "this task. To go there, open it: the user is asked first."
            )
            await _abort(route)
            return
        if not allowed(url, self.sites) and (why := await self._closed_to_pages(url)):
            self.note(f"Blocked a request to {host_words(url)}: {why}.")
            await _abort(route)
            return
        if _navigation(request):
            await self._follow_by_hand(route)
            return
        with contextlib.suppress(PlaywrightError):
            await route.continue_()

    async def _follow_by_hand(self, route: Route) -> None:
        """A page visit is fetched without following its redirects (security review M3): the
        browser follows a redirect on its own, and its later hops never reach this guard (not even
        when the redirect is handed to it from here). So each hop's target is checked here like a
        visit of its own, and one that passes is left for ``settle`` to visit as a new navigation,
        which comes through this guard again. Each address is asked for once."""
        request = route.request
        frame = request.frame
        self._fetching += 1
        self._fetched.clear()
        try:
            try:
                response = await route.fetch(max_redirects=0)
            except PlaywrightError as exc:
                # The page could not be reached: say why, as Chrome would (review of #257).
                self.note(f"{host_words(request.url)} could not be reached ({_net_error(exc)}).")
                with contextlib.suppress(PlaywrightError):
                    await route.abort(_abort_code(exc))
                return
            try:
                await self._answer(route, frame, response)
            finally:
                with contextlib.suppress(PlaywrightError):
                    await response.dispose()
        finally:
            self._fetching -= 1
            if self._fetching == 0:
                self._fetched.set()

    async def _answer(self, route: Route, frame: Frame, response: APIResponse) -> None:
        request = route.request
        location = response.headers.get("location")
        hops = self._hops.get(frame, 0)
        if not (300 <= response.status < 400 and location):
            self._hops.pop(frame, None)
            with contextlib.suppress(PlaywrightError):
                await route.fulfill(response=response)
            return
        target = urljoin(request.url, location)
        why = await self._refused_hop(target, top=_top_navigation(request))
        if why is None and response.status in (307, 308) and request.method not in ("GET", "HEAD"):
            why = "it would send the form again, and Enzo follows only redirects to a page"
        if why is None and hops >= MAX_HOPS:
            why = f"the page redirected more than {MAX_HOPS} times"
        if why is not None:
            self._hops.pop(frame, None)
            self.note(f"Blocked a redirect to {host_words(target)}: {why}.")
            await _abort(route)
            return
        self._next_hops[frame] = (target, hops + 1)
        with contextlib.suppress(PlaywrightError):
            await route.abort("aborted")  # the visit goes on at the checked address

    async def _follow_hops(self) -> None:
        """Visit the redirects the guard checked (``_follow_by_hand``), the main window first.
        Waits for visits still being fetched, so a redirect a step started is followed in it."""
        while not self.closed:
            await asyncio.sleep(0)  # let a visit the step just started reach the guard
            if self._fetching:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._fetched.wait(), NAVIGATION_TIMEOUT_MS / 1000)
            if not self._next_hops:
                break
            frame = next(
                (f for f in self._next_hops if f.parent_frame is None), next(iter(self._next_hops))
            )
            url, hops = self._next_hops.pop(frame)
            if frame.is_detached():
                continue
            self._hops[frame] = hops
            with contextlib.suppress(PlaywrightError):
                await frame.goto(url, wait_until="domcontentloaded", timeout=NAVIGATION_TIMEOUT_MS)
        self._hops.clear()

    async def _refused_hop(self, url: str, *, top: bool) -> str | None:
        """Why a redirect may not lead here, or None: the same rules as a visit."""
        if urlsplit(url).scheme not in ("http", "https"):
            return "pages lead only to web addresses"
        if await self._is_own_gateway(url):
            return "pages never reach Enzo's own gateway"
        if top and not allowed(url, self.sites):
            return "it is not one of the sites approved for this task"
        if not allowed(url, self.sites) and (why := await self._closed_to_pages(url)):
            return why
        return None

    async def guard_socket(self, socket: WebSocketRoute) -> None:
        """WebSockets get the same private-network guard as other requests."""
        url = _as_web(socket.url)
        blocked = self.closed or await self._is_own_gateway(url)
        if (
            not blocked
            and not allowed(url, self.sites)
            and (why := await self._closed_to_pages(url))
        ):
            self.note(f"Blocked a connection to {host_words(url)}: {why}.")
            blocked = True
        if blocked:
            with contextlib.suppress(PlaywrightError):
                await socket.close()
            return
        socket.connect_to_server()

    async def _closed_to_pages(self, url: str) -> str | None:
        """Why a page may not reach this address on its own, or None: it is inside the private
        network, or its name could not be looked up here."""
        found = await self._lookup(url)
        if found == "private":
            return "it is inside a private network"
        if found == "unknown":
            return "Enzo could not find its address"
        return None

    async def _lookup(self, url: str) -> Literal["public", "private", "unknown"]:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https", "ws", "wss"):
            return "public"
        host = parts.hostname or ""
        port = parts.port or (443 if parts.scheme in ("https", "wss") else 80)
        key = f"{host}:{port}"
        if key in self._private:
            return "private" if self._private[key] else "public"
        private = await private_addresses(host, port)
        if private is None:
            # A name this computer cannot look up is refused (M3): the browser may still find it
            # (a VPN's names, .local), and then nothing here checked where it leads. Behind a
            # proxy the proxy looks names up, as for read_page (ADR 0011). Not kept: one failed
            # lookup (a timeout) must not close the site for the rest of the task.
            return "public" if proxied(host) else "unknown"
        self._private[key] = bool(private)
        return "private" if private else "public"

    async def _is_own_gateway(self, url: str) -> bool:
        """Enzo's own gateway listens on this machine: no page may reach it, approved or not."""
        if self.own_port is None:
            return False
        parts = urlsplit(url)
        # A name that could not be looked up counts too: it may still lead here.
        return parts.port == self.own_port and await self._lookup(url) != "public"

    def watch(self, page: Page) -> None:
        """Handle what a page may throw at Enzo: dialogs, file pickers, downloads."""
        page.on("dialog", self._dialog)
        page.on("filechooser", self._file_chooser)
        page.on("download", self._download)
        page.set_default_timeout(ACTION_TIMEOUT_MS)
        page.set_default_navigation_timeout(NAVIGATION_TIMEOUT_MS)

    async def _dialog(self, dialog: Dialog) -> None:
        # "Leave this page?", "Delete everything?": the safe answer is no, and the brain is told.
        self.note(f"The page showed a dialog, answered no: {plain_words(dialog.message, 160)}")
        with contextlib.suppress(PlaywrightError):
            await dialog.dismiss()

    def _file_chooser(self, _chooser: FileChooser) -> None:
        self.note("The page asked for a file to upload; Enzo does not upload files.")

    def _download(self, download: Download) -> None:
        name = plain_words(download.suggested_filename, 60)
        self.note(f"The page started a download ({name}); Enzo does not keep downloads.")

    def on_new_page(self, page: Page) -> None:
        """A link or the page opened a new tab: Enzo follows it there."""
        self.watch(page)
        self.page = page
        self.note("The page opened a new tab; Enzo is on it now. Go back to return.")

    # -- endings ------------------------------------------------------------------------------

    def require_open(self) -> None:
        if self.closed:
            raise self.ended()

    def ended(self) -> Exception:
        if self.stopped:
            return ToolStoppedError("Stopped: the user stopped the browser task.")
        return BrowserToolError("the browser task has ended; start a new one to continue")

    def failed(self, exc: PlaywrightError, what: str) -> Exception:
        """A Playwright failure in plain words: a stop is a stop, a timeout says so."""
        if self.closed:
            return self.ended()
        if isinstance(exc, PlaywrightTimeoutError):
            return BrowserToolError(f"{what}: the page did not respond in time")
        first = str(exc).strip().split("\n", 1)[0]
        return BrowserToolError(f"{what}: {plain_words(first, 200)}")


async def _secret_fields(frame: Frame) -> list[Locator]:
    """The password, card and one-time-code fields of one frame."""
    fields = frame.locator("input, textarea")
    found = await fields.evaluate_all(f"(els) => els.map({FIELD_JS})")
    return [
        fields.nth(i)
        for i, data in enumerate(found)
        if secret_kind(Field.model_validate(data)) is not None
    ]


async def _secret_boxes(page: Page) -> list[FloatRect] | None:
    """Where the secret fields of the page and its frames are, in the page's CSS pixels. None: the
    page changed while it was read, so nobody can say."""
    try:
        # A frame with no address yet (a lazy one below the fold) has nothing in it, and asking it
        # would wait until it loads.
        per_frame = await asyncio.gather(*(_secret_fields(f) for f in page.frames if f.url))
        boxes = [
            await field.bounding_box(timeout=BOX_TIMEOUT_MS)
            for fields in per_frame
            for field in fields
        ]
    except PlaywrightError:
        return None
    return [box for box in boxes if box is not None]


def _black_out(picture: bytes, boxes: list[FloatRect], page_width: float) -> bytes:
    with Image.open(io.BytesIO(picture)) as shot:
        draw, k = ImageDraw.Draw(shot), shot.width / page_width
        for box in boxes:
            left, top = math.floor(box["x"] * k), math.floor(box["y"] * k)
            right = math.ceil((box["x"] + box["width"]) * k)
            bottom = math.ceil((box["y"] + box["height"]) * k)
            draw.rectangle((left, top, right, bottom), fill="black")
        out = io.BytesIO()
        shot.save(out, shot.format, quality=JPEG_QUALITY)
        return out.getvalue()


def hide_card_numbers(text: str) -> str:
    """Card numbers shown as page text are cut to their last four digits."""

    def cut(m: re.Match[str]) -> str:
        found = m.group(0)
        return f"•••• {re.sub(r'\D', '', found)[-4:]}" if looks_like_card(found) else found

    return _CARD_TEXT.sub(cut, text)


def _as_web(url: str) -> str:
    """``ws://`` and ``wss://`` addresses checked as the ``http``/``https`` sites they are on."""
    if url.startswith("ws://"):
        return f"http://{url[5:]}"
    if url.startswith("wss://"):
        return f"https://{url[6:]}"
    return url


def _navigation(request: Request) -> bool:
    """A page or frame visit (the requests a redirect can turn into a visit elsewhere)."""
    try:
        return request.is_navigation_request()
    except PlaywrightError:
        return False


def _top_navigation(request: Request) -> bool:
    try:
        return request.is_navigation_request() and request.frame.parent_frame is None
    except PlaywrightError:  # a request without a frame (a worker): not a page visit
        return False


def proxy_settings() -> ProxySettings | None:
    """The proxy in the environment (``HTTPS_PROXY``, ``HTTP_PROXY``, ``NO_PROXY``), for both
    Chrome and the guard's fetches. None: no proxy (a system PAC file is not read)."""
    proxies = urllib.request.getproxies()
    server = proxies.get("https") or proxies.get("http")
    if not server:
        return None
    parts = urlsplit(server if "://" in server else f"http://{server}")
    if not parts.hostname:
        return None
    host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
    settings: ProxySettings = {
        "server": f"{parts.scheme}://{host}" + (f":{parts.port}" if parts.port else "")
    }
    if parts.username:
        settings["username"] = urllib.parse.unquote(parts.username)
        settings["password"] = urllib.parse.unquote(parts.password or "")
    bypass = proxies.get("no")
    if bypass:
        settings["bypass"] = bypass
    return settings


def _net_error(exc: PlaywrightError) -> str:
    """The first line of a failed fetch, in a few words."""
    return plain_words(str(exc).strip().split("\n", 1)[0], 120)


#: How a failed fetch is passed on to the page, so Chrome shows (and ``goto`` reports) why.
_NET_CODES = (
    (("ENOTFOUND", "EAI_AGAIN", "getaddrinfo"), "namenotresolved"),
    (("ECONNREFUSED",), "connectionrefused"),
    (("ECONNRESET",), "connectionreset"),
    (("ETIMEDOUT", "Timeout", "timed out"), "timedout"),
    (("EHOSTUNREACH", "ENETUNREACH"), "addressunreachable"),
)


def _abort_code(exc: PlaywrightError) -> str:
    text = str(exc)
    return next((code for words, code in _NET_CODES if any(w in text for w in words)), "failed")


async def _abort(route: Route) -> None:
    with contextlib.suppress(PlaywrightError):
        await route.abort("blockedbyclient")


class Browsers:
    """The browser tasks of this gateway: at most one at a time (one profile, one window)."""

    def __init__(
        self,
        profile: Path,
        *,
        executable: Path | None = None,
        headless: bool | None = None,
        own_port: int | None = None,
        idle_close_s: float = IDLE_CLOSE_S,
        sandbox: bool | None = None,
        notify_user: Notify = silent,
    ) -> None:
        self.profile = profile
        self.notify_user = notify_user
        self._executable = executable
        self._headless = headless
        self._own_port = own_port
        self._idle_close_s = idle_close_s
        self._sandbox = sandbox
        self._pw: Playwright | None = None
        self._sessions: dict[uuid.UUID, Session] = {}
        self._idle: dict[uuid.UUID, asyncio.TimerHandle] = {}
        #: Chats whose kept page gave way to another chat's task: why, for their Take control.
        self._gave_way: dict[uuid.UUID, str] = {}
        self._closing: set[asyncio.Task[bool]] = set()
        self._starting = asyncio.Lock()

    @property
    def sandbox(self) -> bool:
        """Chrome's sandbox stays on (Playwright turns it off by default); Linux cannot sandbox
        a browser run as root."""
        if self._sandbox is not None:
            return self._sandbox
        return not (hasattr(os, "geteuid") and os.geteuid() == 0)

    @property
    def own_port(self) -> int | None:
        return self._own_port

    @property
    def headless(self) -> bool:
        return self._headless if self._headless is not None else not has_display()

    def get(self, conversation: uuid.UUID | None) -> Session:
        session = self._sessions.get(conversation) if conversation else None
        if session is None:
            msg = "no browser task is running in this chat; start one first"
            raise BrowserToolError(msg)
        session.refuse_if_controlled()
        self._cancel_idle(session.conversation)
        return session

    def peek(self, conversation: uuid.UUID) -> Session | None:
        """The chat's task if any, leaving its idle timer alone (the user's preview, ADR 0099)."""
        return self._sessions.get(conversation)

    def active(self, conversation: uuid.UUID) -> bool:
        return conversation in self._sessions

    def take_control(self, conversation: uuid.UUID) -> Control:
        """The user takes control (ADR 0111). The task stays open while they use it."""
        session = self._controlled(conversation)
        held = session.take_control()
        self._close_later(conversation)
        return held

    def used(self, conversation: uuid.UUID) -> None:
        """The user clicked or typed: the task stays open for another idle period."""
        if conversation in self._sessions:
            self._close_later(conversation)

    def hand_back(self, conversation: uuid.UUID) -> bool:
        session = self._controlled(conversation)
        ended = session.end_control("they handed it back")
        if ended:
            self._close_later(conversation)
        return ended

    def _controlled(self, conversation: uuid.UUID) -> Session:
        session = self._sessions.get(conversation)
        if session is None:
            raise ControlError(
                self.gave_way(conversation) or "no browser task is running in this chat"
            )
        return session

    def gave_way(self, conversation: uuid.UUID) -> str | None:
        """Why this chat's kept page is gone, when another chat's task closed it."""
        return self._gave_way.get(conversation)

    async def _make_room(self) -> None:
        """Before a new task: a page kept only for the user to type a secret, and that nobody has
        taken control of, gives way, so a page can't hold the one browser for every chat just by
        showing a password field. The check and the close happen with no wait between them, so
        a Take control that comes first keeps the page, and one that comes after is told why."""
        other = next(iter(self._sessions.values()), None)
        if other is None or not other.kept_for_user or other.controller() is not None:
            return
        self._gave_way[other.conversation] = GAVE_WAY
        await self.close(other.conversation, why="gave way")

    async def start(
        self, conversation: uuid.UUID, task: str, sites: list[str], url: str
    ) -> Session:
        """Open the browser for an approved task. A new task in the same chat replaces the old."""
        approved = list(dict.fromkeys(site_or_error(site) for site in sites))
        async with self._starting:
            await self.close(conversation, why="replaced")
            self._gave_way.pop(conversation, None)
            await self._make_room()
            other = next(iter(self._sessions.values()), None)
            if other is not None:
                msg = "the browser is busy with a task in another chat; try again when it is done"
                raise BrowserToolError(msg)
            context = await self._launch()
            page = context.pages[0] if context.pages else await context.new_page()
            session = Session(conversation, task, approved, context, page, self._own_port)
            session.watch(page)
            context.on("page", session.on_new_page)
            await context.route("**/*", session.guard)
            await context.route_web_socket("**/*", session.guard_socket)
            self._sessions[conversation] = session
        log.info("browser.start", extra={"sites": len(sites), "headless": self.headless})
        notify(BrowserInUse(host_words(url)))  # the sign shows while the first page loads
        await session.goto(url)
        return session

    async def _launch(self) -> BrowserContext:
        launch = find_browser(self._executable)
        if self._executable is not None and launch is None:
            msg = f"ENZO_BROWSER_PATH points at {self._executable}, which does not exist"
            raise BrowserToolError(msg)
        if self._pw is None:
            self._pw = await async_playwright().start()
        prepare_profile(self.profile)
        try:
            return await self._pw.chromium.launch_persistent_context(
                str(self.profile),
                executable_path=launch.executable if launch else None,
                headless=self.headless,
                chromium_sandbox=self.sandbox,
                accept_downloads=False,
                # Service workers would answer requests the guard never sees.
                service_workers="block",
                no_viewport=not self.headless,
                # Page visits are fetched by the guard (``_follow_by_hand``), outside Chrome's own
                # network stack: they need the proxy named here to use the user's proxy at all.
                proxy=proxy_settings(),
                timeout=NAVIGATION_TIMEOUT_MS,
            )
        except PlaywrightError as exc:
            if launch is None:
                msg = (
                    "no browser was found: install Google Chrome, or set ENZO_BROWSER_PATH to a "
                    "Chrome, Edge or Chromium executable"
                )
                raise BrowserToolError(msg) from exc
            first = str(exc).strip().split("\n", 1)[0]
            msg = f"could not start {launch.label}: {plain_words(first, 200)}"
            raise BrowserToolError(msg) from exc

    async def close(self, conversation: uuid.UUID, *, why: str = "done") -> bool:
        """Close a chat's browser task. True if one was open."""
        self._cancel_idle(conversation)
        session = self._sessions.pop(conversation, None)
        if session is None:
            return False
        session.closed = True
        session.stopped = why == "stopped"
        with contextlib.suppress(PlaywrightError):
            await session.context.close()
        log.info("browser.close", extra={"why": why})
        notify(BrowserInUse(None))
        return True

    async def close_all(self) -> None:
        for conversation in list(self._sessions):
            await self.close(conversation, why="shutdown")
        if self._pw is not None:
            with contextlib.suppress(PlaywrightError):
                await self._pw.stop()
            self._pw = None

    def recover(self) -> int:
        """Close browsers left running on Enzo's profile by a gateway that crashed."""
        marker = f"--user-data-dir={self.profile}"
        left: list[psutil.Process] = []
        for proc in psutil.process_iter(["cmdline"]):
            with contextlib.suppress(psutil.Error):
                if marker in (proc.info.get("cmdline") or []):
                    left.append(proc)
        for proc in left:
            with contextlib.suppress(psutil.Error):
                proc.terminate()
        _, alive = psutil.wait_procs(left, timeout=3)
        for proc in alive:
            with contextlib.suppress(psutil.Error):
                proc.kill()
        if left:
            log.warning("browser.recovered", extra={"processes": len(left)})
        return len(left)

    # -- the turn's life (ConversationService hooks) -------------------------------------------

    async def turn_ended(self, conversation: uuid.UUID, stop: str | None) -> None:
        """A turn ended: its browser task ends too, unless it waits for the user's yes."""
        if conversation not in self._sessions:
            return
        # The user waits for a yes, or has control: the page stays for them (ADR 0111).
        if stop == "approval_pending" or self._sessions[conversation].controller() is not None:
            self._close_later(conversation)
            if stop != "approval_pending":
                return
            # The user follows Enzo in the browser window, not in the chat (#87).
            site = self._sessions[conversation].site
            await self.notify_user(WAITING, f"{site} · approve or decline in Enzo")
            return
        if await self._sessions[conversation].asks_for_a_secret():
            # A sign-in or code only the user can type: the page stays so they can take control,
            # even when the reply only told them to (no card). It closes after a while, on the
            # next message, or when another chat needs the browser before they take control.
            self._sessions[conversation].kept_for_user = True
            self._close_later(conversation)
            return
        await self.close(conversation, why="turn ended")

    async def moved_on(self, conversation: uuid.UUID) -> None:
        """A new message: a task still waiting for approval is over."""
        self._gave_way.pop(conversation, None)
        await self.close(conversation, why="moved on")

    async def stop(self, conversation: uuid.UUID) -> bool:
        """The user pressed Esc: the browser closes now, cutting off a step in progress."""
        return await self.close(conversation, why="stopped")

    def _close_later(self, conversation: uuid.UUID) -> None:
        self._cancel_idle(conversation)
        loop = asyncio.get_running_loop()

        def expire() -> None:
            self._idle.pop(conversation, None)
            task = loop.create_task(self.close(conversation, why="idle"))
            self._closing.add(task)
            task.add_done_callback(self._closing.discard)

        self._idle[conversation] = loop.call_later(self._idle_close_s, expire)

    def _cancel_idle(self, conversation: uuid.UUID) -> None:
        handle = self._idle.pop(conversation, None)
        if handle is not None:
            handle.cancel()


def site_or_error(text: str) -> str:
    """A site the brain named, normalised, or a plain-language error."""
    try:
        return site_of(text)
    except ValueError as exc:
        raise BrowserToolError(str(exc)) from exc
