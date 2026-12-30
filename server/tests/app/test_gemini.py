"""Gemini as someone who has a key uses it: the real app, gateway and database, scripted Gemini."""

from playwright.sync_api import Page, expect

from enzo.brain.config import load_config
from tests.app import gemini
from tests.app.conftest import DESKTOP, Enzo, Open
from tests.fakes import fake_key
from tests.images.pictures import screenshot


def _accounts(page: Page) -> None:
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("button", name="Accounts", exact=True).last.click()


def test_a_key_connects_gemini_and_every_kind_of_message_goes_there(
    open_enzo: Open, enzo: Enzo
) -> None:
    page = open_enzo(DESKTOP)
    _accounts(page)
    card = page.locator("li.account").filter(has_text="Gemini")
    card.get_by_role("button", name="Connect Gemini").click()  # this branch hides key boxes until asked
    expect(card).to_contain_text("with a free key, Google may read")
    assert card.get_by_role("link", name="Get a key").get_attribute("href") == (
        "https://aistudio.google.com/apikey"
    )
    card.get_by_label("gemini API key").fill(fake_key("gemini"))
    card.get_by_role("button", name="Connect").click()
    expect(card).to_contain_text("Connected Gemini.")
    page.reload()
    brains = [n for n, b in load_config().brains.items() if b.provider_name == "gemini"]
    try:
        with enzo.http() as http:
            listed = {b["name"]: b for b in http.get("/brains").json()}
            assert all(listed[n]["available"] and listed[n]["vision"] for n in brains)
            picture = http.post(
                "/images", content=screenshot(), headers={"content-type": "image/png"}
            ).raise_for_status()
            for name in brains:
                gemini.CALLS.clear()
                chat = http.post("/conversations", json={"brain": name}).raise_for_status().json()
                turns = f"/conversations/{chat['id']}/turns"
                for body in (
                    {"message": "hello there"},
                    {"message": f'tool create_file {{"path": "{name}.md", "content": "hi"}}'},
                    {"message": "what is this", "images": [picture.json()["id"]]},
                ):
                    http.post(turns, json=body).raise_for_status()
                asked = {load_config().brains[name].model}
                assert {model for model, _ in gemini.CALLS} == asked
                assert all(body["store"] is False for _, body in gemini.CALLS)
                assert http.get(f"/files/{name}.md").text == "hi"
                last = gemini.CALLS[-1][1]["contents"][-1]["parts"]
                assert any("inlineData" in part for part in last)
                used = http.get(f"/conversations/{chat['id']}/usage").raise_for_status().json()
                assert used["total"]["cost_usd"] > 0
    finally:
        with enzo.http() as http:
            http.delete("/connections/gemini").raise_for_status()
