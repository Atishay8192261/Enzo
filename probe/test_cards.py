"""Pictures of the command cards, as the real web app draws them (probe branch only)."""
import base64, json, sys
from tests.app.conftest import Enzo, Open

def test_cards(enzo: Enzo, open_enzo: Open, tmp_path_factory) -> None:
    home = next(p for p in tmp_path_factory.getbasetemp().iterdir() if p.name.startswith("home"))
    for rel in ("Downloads/lease.pdf", ".new-tool/settings.json"):
        (home / rel).parent.mkdir(exist_ok=True); (home / rel).write_text("x")
    chats = {}
    for name, args in [
        ("plain", {"command": "python3 -c 'print(6 * 7)'"}),
        ("internet", {"command": "curl -sSO https://example.com/index.html", "internet": True}),
        ("computer", {"command": "python3 load.py --db localhost", "this_computer": True}),
        ("paths", {"command": "cp ~/Downloads/lease.pdf . && ls"}),
        ("hidden", {"command": "cat ~/.new-tool/settings.json", "hidden": ["~/.new-tool/settings.json"]}),
        ("refused", {"command": "docker ps"}),
        ("outside", {"command": "docker ps", "outside_sandbox": True, "why_outside": "Docker runs outside the sandbox"}),
    ]:
        page = open_enzo({"width": 1100, "height": 900})
        try:
            said = "tool run_command " + json.dumps(args)
            chats[name] = enzo.say(said, chats["refused"] if name == "outside" else None)
            page.get_by_role("button", name="Home", exact=True).click() if page.get_by_role("button", name="Home", exact=True).count() else None
            page.get_by_role("button", name="Review").first.click()
            page.get_by_role("button", name="Allow", exact=True).last.wait_for()
            page.wait_for_timeout(400)
            shot(page.locator("section.approval").last, name)
            page.get_by_role("button", name="Allow", exact=True).last.click()
            page.get_by_text("Done with that.").last.wait_for(); page.wait_for_timeout(400)
            if name in ("refused", "plain", "outside"):
                shot(page, name + "-after")
        except Exception as why:
            shot(page, name + "-error"); print("ERR", name, str(why)[:300], file=sys.__stdout__)
        page.context.close()

def shot(what, name):
    data = base64.b64encode(what.screenshot(type="jpeg", quality=72)).decode()
    sys.__stdout__.write(f"\nPIC {name} {data}\n"); sys.__stdout__.flush()
