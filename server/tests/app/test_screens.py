"""Every screen of the web app, laid out by a real browser at the sizes people have."""

from pathlib import Path

import pytest
from playwright.sync_api import Page, ViewportSize

from tests.app.conftest import DESKTOP, PHONE, SMALL_PHONE, Enzo, Open

SIZES = [
    pytest.param(SMALL_PHONE, id="small-phone"),
    pytest.param(PHONE, id="phone"),
    pytest.param(DESKTOP, id="desktop"),
]
SECTIONS = [
    "Accounts",
    "Connections",
    "Phone",
    "Enzo",
    "About you",
    "Memories",
    "Quiet hours",
    "Spending",
    "Images and videos",
    "Scheduled tasks",
    "Code projects",
    "Playbooks",
    "Appearance",
    "About Enzo",
]

#: Controls a person cannot reach: past the window's sides, and in nothing that scrolls sideways.
OUT_OF_REACH = """() => {
  const width = document.documentElement.clientWidth;
  const scrolls = (e) => {
    for (let up = e.parentElement; up; up = up.parentElement) {
      const how = getComputedStyle(up).overflowX;
      if ((how === "auto" || how === "scroll") && up.scrollWidth > up.clientWidth) return true;
    }
    return false;
  };
  return [...document.querySelectorAll("button, a, input, select, textarea")]
    .filter((e) => !e.closest("[inert]") && getComputedStyle(e).visibility !== "hidden")
    .map((e) => [e, e.getBoundingClientRect()])
    .filter(([, at]) => at.width && at.height && (at.left < -1 || at.right > width + 1))
    .filter(([e]) => !scrolls(e))
    .map(([e, at]) => `${e.ariaLabel || e.textContent} ${at.left}..${at.right} of ${width}`);
}"""

#: Words drawn over two lines, cut in the middle, inside ``selector``.
SPLIT_WORDS = """(selector) => {
  const split = [];
  for (const cell of document.querySelectorAll(selector)) {
    const walk = document.createTreeWalker(cell, NodeFilter.SHOW_TEXT);
    for (let node = walk.nextNode(); node; node = walk.nextNode()) {
      for (const word of node.data.matchAll(/\\S+/g)) {
        const range = document.createRange();
        range.setStart(node, word.index);
        range.setEnd(node, word.index + word[0].length);
        const lines = new Set([...range.getClientRects()].map((r) => Math.round(r.top)));
        if (lines.size > 1) split.push(word[0]);
      }
    }
  }
  return split;
}"""

LONG = "What is the plan for a long weekend in Portland with my sister and two dogs"


@pytest.fixture(scope="module")
def chats(enzo: Enzo) -> dict[str, str]:
    """A few chats, one of them with a long name (a chat is named after its first message)."""
    enzo.say(LONG)
    return {
        "table": enzo.say("Compare kettles in a table"),
        "file": enzo.say('tool create_file {"path": "packing.md", "content": "- typography"}'),
        "short": enzo.say("ok then"),
    }


def _open_chat(page: Page, name: str) -> None:
    page.get_by_role("button", name="Projects", exact=True).click()
    page.locator(".projects-page .room").filter(has_text=name).first.click()
    page.locator(".items .by").last.wait_for()


@pytest.mark.parametrize("size", SIZES)
def test_every_control_is_on_the_screen(
    open_enzo: Open, chats: dict[str, str], size: ViewportSize
) -> None:
    page = open_enzo(size)
    gone: dict[str, list[str]] = {}

    def look(where: str) -> None:
        if found := page.evaluate(OUT_OF_REACH):
            gone[where] = found

    look("start")
    home = page.get_by_role("button", name="Home", exact=True)
    if home.count():
        home.click()
        look("home")
    page.get_by_role("button", name="Projects", exact=True).click()
    page.locator(".projects-page .room").first.wait_for()
    look("projects")
    _open_chat(page, "Compare kettles")
    look("chat")
    page.get_by_role("button", name="More", exact=True).click()
    page.get_by_role("group", name="Chat menu").wait_for()
    look("chat menu")
    page.keyboard.press("Escape")
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("heading", name="Settings", exact=True).wait_for()
    look("settings")
    for section in SECTIONS:
        page.get_by_role("button", name=section, exact=True).last.click()
        page.get_by_role("button", name="Back to Settings").wait_for()
        look(section)
        page.get_by_role("button", name="Back to Settings").click()
    assert gone == {}


@pytest.mark.parametrize("size", SIZES)
def test_a_table_never_cuts_a_word_or_a_price_in_two(
    open_enzo: Open, chats: dict[str, str], size: ViewportSize
) -> None:
    page = open_enzo(size)
    _open_chat(page, "Compare kettles")
    page.get_by_role("cell", name="$45.50").wait_for()
    assert page.evaluate(SPLIT_WORDS, "th, td") == []


def test_a_short_reply_stays_on_one_line_on_a_phone(open_enzo: Open, chats: dict[str, str]) -> None:
    page = open_enzo(PHONE)
    _open_chat(page, "ok then")
    reply = page.locator(".bubble-row.left .bubble p").last
    assert reply.inner_text() == "You said: ok then"
    assert reply.evaluate("e => e.getBoundingClientRect().height") < 30


def test_a_step_shows_its_letters_whole(open_enzo: Open, chats: dict[str, str]) -> None:
    """The tails of g, p and y were cut off: the line was as tall as the letters' bodies."""
    page = open_enzo(DESKTOP)
    _open_chat(page, "create_file")
    step = page.locator(".pill-step .line").filter(has_text="packing.md")
    assert step.evaluate("e => e.scrollHeight <= e.clientHeight")


@pytest.mark.parametrize(
    ("mode", "colors"),
    [
        ("light", ["rgb(249, 249, 250)", "rgb(29, 29, 31)"]),
        ("dark", ["rgb(29, 29, 31)", "rgb(245, 245, 247)"]),
    ],
)
def test_the_button_that_ends_arranging_can_be_read(
    open_enzo: Open, chats: dict[str, str], mode: str, colors: list[str]
) -> None:
    """The mouse is still on it after Arrange: the hover's look hid the word Done. The look is
    chosen here: on Auto it follows the clock, and this passed only at night."""
    page = open_enzo(DESKTOP)
    page.evaluate("m => localStorage.setItem('enzo.appearance', JSON.stringify({mode: m}))", mode)
    page.reload()
    page.get_by_role("button", name="Home full window").click()
    page.get_by_role("button", name="Arrange").click()
    done = page.get_by_role("button", name="Done", exact=True)
    shown = done.evaluate("e => [getComputedStyle(e).color, getComputedStyle(e).backgroundColor]")
    assert shown == colors


def test_a_card_says_what_a_command_opens_on_a_line_of_its_own(
    enzo: Enzo, open_enzo: Open, tmp_path: Path
) -> None:
    """Run together, the end of the command's text could pass for Enzo's own words."""
    enzo.say(f'tool run_command {{"command": "ls {tmp_path}"}}')
    page = open_enzo(DESKTOP)
    page.get_by_role("button", name="Review").first.click()
    words = page.locator(".approval .summary").last.inner_text()
    page.get_by_role("button", name="Deny", exact=True).last.click()
    assert words == f"Run this in your Enzo folder: ls {tmp_path}\nIt can also open: {tmp_path}"
