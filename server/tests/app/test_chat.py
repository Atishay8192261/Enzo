"""A first chat, as someone new has it: the real app, gateway and database, and a scripted model."""

from playwright.sync_api import Browser, Page, expect

from tests.app import model
from tests.app.conftest import DESKTOP, PHONE, Enzo, Open


def _new_chat(page: Page) -> None:
    page.get_by_role("button", name="Projects", exact=True).click()
    page.get_by_role("button", name="New chat", exact=True).first.click()


def _send(page: Page, text: str) -> None:
    page.get_by_role("textbox", name="Message", exact=True).fill(text)
    page.keyboard.press("Enter")


def _reply(page: Page, text: str) -> None:
    page.locator(".items .bubble-row.left").filter(has_text=text).first.wait_for()


def test_a_reply_can_be_stopped_and_a_message_waits_its_turn(open_enzo: Open) -> None:
    page = open_enzo(PHONE)
    _new_chat(page)
    _send(page, "tell me a long story")
    _reply(page, "Sentence 20 of a long story.")
    page.get_by_role("button", name="Stop", exact=True).click()
    _reply(page, "Stopped.")
    assert "Sentence 59" not in page.locator(".items").inner_text()

    _send(page, "another long story")
    page.get_by_role("button", name="Stop", exact=True).wait_for()
    _send(page, "and then this")
    waiting = page.locator(".waiting")
    waiting.get_by_role("button", name="Send now").click()
    _reply(page, "You said: and then this")

    page.reload()  # everything said is still there, the stopped replies too
    page.get_by_role("button", name="Projects", exact=True).click()
    page.locator(".projects-page .room").filter(has_text="tell me a long story").first.click()
    _reply(page, "You said: and then this")
    assert page.locator(".items .bubble-row.right").count() == 3


def test_what_is_sent_while_enzo_works_is_the_same_in_every_window(open_enzo: Open) -> None:
    """Added to the job, sent later, moved, changed and removed, from a computer and a phone
    (ADR 0117)."""
    model.GO_ON.clear()
    desk = open_enzo(DESKTOP)
    _new_chat(desk)
    work = 'slowly tool create_file {"path": "trip.md", "content": "Lisbon"}'
    _send(desk, work)
    desk.get_by_role("button", name="Stop", exact=True).wait_for()
    phone = open_enzo(PHONE)
    phone.get_by_role("button", name="Projects", exact=True).click()
    phone.locator(".projects-page .room").filter(has_text="slowly tool").first.click()
    phone.get_by_role("button", name="Stop", exact=True).wait_for()  # it follows the job

    for page, text in ((desk, "one for later"), (phone, "two for later"), (desk, "a mistake")):
        page.get_by_role("textbox", name="Message", exact=True).fill(text)
        page.get_by_role("button", name="Send later").click()
        for window in (desk, phone):
            window.locator(".waiting li").filter(has_text=text).wait_for()
    _send(phone, "no museums")  # joins the job
    wrong = phone.locator(".waiting li").filter(has_text="a mistake")
    wrong.get_by_role("button", name="Remove").click()
    desk.get_by_role("button", name="Move “two for later”").press("ArrowUp")
    desk.get_by_text("no museums").first.wait_for()  # Enzo has it, and the new order
    next_up = phone.locator(".waiting li").filter(has_text="for later").first
    next_up.filter(has_text="two for later").wait_for()
    model.GO_ON.set()
    for window in (desk, phone):
        window.get_by_text("Enzo got this while working").wait_for()
        _reply(window, "You said: no museums")
        _reply(window, "You said: two for later")
        _reply(window, "You said: one for later")
        window.locator(".waiting").wait_for(state="detached")
        said = window.locator(".items .bubble-row.right").all_inner_texts()
        words = [" ".join(line.split()[:3]) for line in said]  # without the time beside it
        assert [w for w in words if "later" in w] == ["two for later", "one for later"]
        assert not any("a mistake" in w for w in words)


def test_deleting_a_file_waits_for_a_yes(open_enzo: Open, enzo: Enzo) -> None:
    enzo.say('tool create_file {"path": "old.md", "content": "hello"}')
    page = open_enzo(DESKTOP)
    _new_chat(page)
    ask = 'tool delete_file {"path": "old.md"}'
    _send(page, ask)
    page.locator(".approval").get_by_role("button", name="Deny").click()
    _reply(page, "Done with that.")
    with enzo.http() as http:
        assert http.get("/files/old.md").status_code == 200
    _send(page, ask)
    page.locator(".approval").get_by_role("button", name="Allow", exact=True).click()
    page.locator(".approval").wait_for(state="detached")
    page.get_by_text("Done with that.").nth(1).wait_for()
    with enzo.http() as http:
        assert http.get("/files/old.md").status_code == 404


def test_words_enzo_never_got_are_back_after_the_tab_was_closed(
    enzo: Enzo, chrome: Browser
) -> None:
    """Half-typed, or sent while Enzo could not be reached: nothing a person wrote is lost, and a
    message goes once. (Its own context: a request that fails is part of it.)"""
    context = chrome.new_context(viewport=DESKTOP)
    context.set_default_timeout(10_000)
    page = context.new_page()
    with enzo.http() as http:
        code = http.post("/auth/web-code").raise_for_status().json()["code"]
    page.goto(f"{enzo.url}/auth/web?code={code}")
    _new_chat(page)
    page.get_by_role("textbox", name="Message", exact=True).fill("half a thought")
    page.wait_for_function("Object.values(localStorage).some((v) => v.includes('half a thought'))")

    def again(page: Page) -> Page:
        chat = page.evaluate("localStorage.getItem('enzo.conversation')")
        page.close()
        page = context.new_page()
        page.goto(enzo.url)
        page.get_by_role("button", name="Settings", exact=True).wait_for()
        assert page.evaluate("localStorage.getItem('enzo.conversation')") == chat
        return page

    page = again(page)
    box = page.get_by_role("textbox", name="Message", exact=True)
    expect(box).to_have_value("half a thought")

    context.route("**/turns", lambda route: route.abort())
    _send(page, "never got there")
    expect(box).to_have_value("")
    page = again(page)
    box = page.get_by_role("textbox", name="Message", exact=True)
    expect(box).to_have_value("never got there")

    context.unroute("**/turns")
    _send(page, "never got there")
    _reply(page, "You said: never got there")
    page = again(page)
    expect(page.get_by_role("textbox", name="Message", exact=True)).to_have_value("")
    page.get_by_role("button", name="Projects", exact=True).click()
    page.locator(".projects-page .room").filter(has_text="never got there").first.click()
    _reply(page, "You said: never got there")
    assert page.locator(".items .bubble-row.right").count() == 1
    context.close()
