"""A first chat, as someone new has it: the real app, gateway and database, and a scripted model."""

from playwright.sync_api import Page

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
