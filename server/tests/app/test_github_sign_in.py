"""Continue with GitHub, in a real browser on a real gateway, with a stand-in for GitHub's pages
(ADR 0127)."""

import sys
from collections.abc import Iterator
from importlib import resources

import pytest
from playwright.sync_api import Page, expect

from tests.app import github as stand_in
from tests.app.conftest import DESKTOP, Enzo, Open, _need, running_enzo


@pytest.fixture(scope="session")
def github() -> Iterator[stand_in.GitHub]:
    with stand_in.github() as fake:
        yield fake


@pytest.fixture(scope="session")
def enzo(github: stand_in.GitHub, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Enzo]:
    """An Enzo whose GitHub is the stand-in; ``open_enzo`` opens this one here. For the session, as
    the browser is: it comes first then, so a run without the web app skips before Chrome starts."""
    if not (resources.files("enzo") / "webapp" / "index.html").is_file():
        _need("the web app is not built into the package (see tests/app/conftest.py)")
    with running_enzo(
        tmp_path_factory.mktemp("github"),
        [sys.executable, "-m", "tests.app.github"],
        GITHUB_STAND_IN=github.url,
        ENZO_GITHUB_CLIENT_SECRET=stand_in.SECRET,
    ) as running:
        github.setup_url = f"{running.url}/auth/github/installed"
        yield running


def accounts(page: Page) -> None:
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("button", name="Accounts", exact=True).last.click()
    page.get_by_role("button", name="Continue with GitHub").wait_for()


def test_approve_choose_repositories_and_land_back_in_enzo(
    open_enzo: Open, enzo: Enzo, github: stand_in.GitHub
) -> None:
    page = open_enzo(DESKTOP)
    accounts(page)
    with page.context.expect_page() as opened:
        page.get_by_role("button", name="Continue with GitHub").click()
    tab = opened.value
    expect(page.get_by_text("Finish signing in with GitHub in the new tab.")).to_be_visible()

    tab.get_by_role("link", name="Authorize").click()
    # Signed in; the same tab is on the page for repositories, and Enzo says so.
    tab.get_by_role("link", name="Install").wait_for()
    assert tab.url == f"{github.url}/install"
    expect(page.get_by_text("One step left: choose the repositories")).to_be_visible()
    expect(page.get_by_role("button", name="Not now")).to_be_visible()

    tab.get_by_role("link", name="Install").click()
    expect(tab.get_by_role("heading", name="Signed in to Enzo")).to_be_visible()
    assert tab.url.startswith(f"{enzo.url}/auth/github/installed")
    expect(
        page.get_by_role("status").filter(has_text="Signed in to GitHub as ada.")
    ).to_be_visible()
    expect(page.get_by_text("One step left")).to_have_count(0)

    with enzo.http() as http:
        out = http.delete("/connections/github").json()
        assert (out["label"], out["remote_sign_out"]) == ("ada", "confirmed")
        github.installed = False


def test_connect_in_setup_goes_straight_to_github_and_stays_in_setup(
    open_enzo: Open, enzo: Enzo, github: stand_in.GitHub
) -> None:
    """Connect used to open Settings > Accounts, to press Continue with GitHub there (ADR 0130)."""
    page = open_enzo(DESKTOP)
    page.route("**/api/setup", lambda r: r.fulfill(json={"done": False, "mac": False}))
    page.reload()
    page.get_by_role("button", name="Wake Enzo up").click()
    page.get_by_role("button", name="Skip", exact=True).click()
    page.get_by_role("button", name="Next", exact=True).click()
    with page.context.expect_page(timeout=3_000) as opened:
        page.get_by_role("button", name="GitHub").click()
    tab = opened.value
    tab.get_by_role("link", name="Authorize").click()
    tab.get_by_role("link", name="Install").click()
    expect(tab.get_by_role("heading", name="Signed in to Enzo")).to_be_visible()

    expect(page.get_by_text("Signed in to GitHub as ada.")).to_be_visible()
    expect(page.get_by_role("heading", name="Make Enzo yours")).to_be_visible()
    expect(page.get_by_role("listitem").filter(has_text="GitHub")).to_contain_text("Connected")
    expect(page.get_by_role("dialog", name="Settings")).to_have_count(0)
    with enzo.http() as http:
        assert http.delete("/connections/github").json()["label"] == "ada"
        github.installed = False


def test_a_code_instead_and_cancel(open_enzo: Open) -> None:
    page = open_enzo(DESKTOP)
    accounts(page)
    with page.context.expect_page() as opened:
        page.get_by_role("button", name="Continue with GitHub").click()
    tab = opened.value
    tab.get_by_role("link", name="Authorize").wait_for()
    page.get_by_role("button", name="Use a code instead").click()
    expect(page.get_by_text("WDJB-0001")).to_be_visible()
    # The page left open connects nothing now, even when approved.
    tab.get_by_role("link", name="Authorize").click()
    expect(tab.get_by_role("heading", name="This sign-in is unknown or expired")).to_be_visible()
    expect(page.get_by_text("WDJB-0001")).to_be_visible()
    page.get_by_role("button", name="Cancel", exact=True).click()
    expect(page.get_by_text("GitHub sign-in cancelled.")).to_be_visible()


def test_refusing_at_github_connects_nothing(open_enzo: Open) -> None:
    page = open_enzo(DESKTOP)
    accounts(page)
    with page.context.expect_page() as opened:
        page.get_by_role("button", name="Continue with GitHub").click()
    tab = opened.value
    tab.get_by_role("link", name="Cancel").click()
    expect(tab.get_by_role("heading", name="GitHub sign-in did not finish")).to_be_visible()
    expect(page.get_by_text("The GitHub sign-in was cancelled")).to_be_visible()
    expect(page.get_by_role("button", name="Continue with GitHub")).to_be_visible()
