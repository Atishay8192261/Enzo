"""Pictures of the command cards, as the real web app draws them (probe branch only)."""
import base64, json, sys
from pathlib import Path
from tests.app.conftest import Enzo, Open

SIZE = {"width": 900, "height": 900}

def shot(page, what, name):
    data = base64.b64encode(what.screenshot(type="jpeg", quality=70)).decode()
    sys.__stdout__.write(f"\nPIC {name} {data}\n"); sys.__stdout__.flush()

def ask(enzo, page, chat, args):
    page.get_by_label("Message", exact=True).first.fill("tool run_command " + json.dumps(args))
    page.keyboard.press("Enter")
    card = page.locator(".approval, [class*=approval]").last
    page.get_by_role("button", name="Allow", exact=True).last.wait_for()
    return card

def test_cards(enzo: Enzo, open_enzo: Open, tmp_path_factory) -> None:
    home = next(p for p in tmp_path_factory.getbasetemp().iterdir() if p.name.startswith("home"))
    (home / "Downloads").mkdir(exist_ok=True)
    (home / "Downloads" / "lease.pdf").write_text("x")
    page = open_enzo(SIZE)
    for name, args in [
        ("plain", {"command": "python3 -c 'print(6 * 7)'"}),
        ("internet", {"command": "curl -sSO https://example.com/index.html", "internet": True}),
        ("paths", {"command": "cp ~/Downloads/lease.pdf . && ls"}),
        ("refused", {"command": "docker ps"}),
        ("outside", {"command": "docker ps", "outside_box": True, "why_outside": "Docker is a program outside the sandbox"}),
    ]:
        try:
            if name != "outside":
                page.get_by_role("button", name="New chat", exact=True).first.click()
            card = ask(enzo, page, None, args)
            page.wait_for_timeout(300)
            shot(page, page, name)
            page.get_by_role("button", name="Allow", exact=True).last.click()
            page.get_by_text("Done with that.").last.wait_for()
            page.wait_for_timeout(300)
            for d in page.locator("details:not([open]) > summary").all():
                if d.is_visible(): d.click()
            page.wait_for_timeout(300)
            shot(page, page, name + "-after")
        except Exception as why:
            shot(page, page, name + "-error"); print("ERR", name, str(why)[:600], file=sys.__stdout__)
