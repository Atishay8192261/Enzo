"""Pictures of Settings > Deleted chats and both delete questions (PR 401), for review.

Runs a real gateway on a scratch database with three chats in the trash, signs the web app in
with a one-time code, and takes desktop and phone pictures in light and dark. Throwaway: it lives
only on the pictures branch."""

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx2 as httpx

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "pictures").resolve()
PORT = 8799
BASE = f"http://127.0.0.1:{PORT}"
TITLES = ["Plan my week", "Gift ideas for Mom", "What is a mutex?"]


def token(env: dict[str, str]) -> str:
    return subprocess.run(
        ["uv", "run", "enzo", "token"], env=env, check=True, capture_output=True, text=True
    ).stdout.strip()


def wait_up(proc: subprocess.Popen[bytes]) -> None:
    for _ in range(120):
        if proc.poll() is not None:
            raise SystemExit(f"gateway exited with {proc.returncode}")
        try:
            if httpx.get(f"{BASE}/healthz", timeout=2).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(1)
    raise SystemExit("gateway did not start")


async def seed(url: str, http: httpx.Client) -> None:
    from enzo.brain import Message
    from enzo.store.repository import Store

    store = Store.from_url(url)
    try:
        for title in TITLES:
            chat = await store.create_conversation()
            await store.save_turn(
                chat, messages=[Message.user(title), Message.assistant("Sure, here's a start.")]
            )
            http.patch(f"/conversations/{chat}", json={"title": title}).raise_for_status()
            http.delete(f"/conversations/{chat}").raise_for_status()
    finally:
        await store.close()


def shoot(code_for, mode: str, phone: bool) -> None:
    from playwright.sync_api import sync_playwright

    size = {"width": 390, "height": 844} if phone else {"width": 1280, "height": 860}
    name = f"{'phone' if phone else 'desktop'}-{mode}"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        ctx = browser.new_context(
            viewport=size,
            device_scale_factor=2 if phone else 1,
            is_mobile=phone,
            has_touch=phone,
            color_scheme=mode,
        )
        ctx.add_init_script(
            "try { localStorage.setItem('enzo.appearance', "
            + json.dumps(json.dumps({"mode": mode}))
            + "); localStorage.setItem('enzo.setup.done', '1'); } catch (e) {}"
        )
        page = ctx.new_page()
        try:
            page.goto(f"{BASE}/auth/web?code={code_for()}")
            # The app keeps a live stream open, so the network is never idle: wait for the button.
            settings = page.get_by_role("button", name="Settings", exact=True).or_(
                page.get_by_role("button", name="Settings, update available")
            )
            settings.first.wait_for(timeout=30_000)
            page.wait_for_timeout(800)
            settings.first.click()
            page.get_by_role("button", name="Deleted chats").click()
            page.get_by_text("Delete forever removes a chat for good").wait_for()
            page.get_by_text(TITLES[0]).wait_for()
            page.wait_for_timeout(600)  # the page's own motion settles
            page.screenshot(path=OUT / f"1-list-{name}.png")
            page.get_by_text("What stays?").click()
            page.get_by_text("pictures no other chat shows").wait_for()
            page.wait_for_timeout(300)
            page.screenshot(path=OUT / f"4-what-stays-{name}.png")
            page.get_by_text("What stays?").click()
            kept = page.evaluate("document.activeElement && document.activeElement.textContent")
            print(name, "focus before a question:", kept)
            page.get_by_role("button", name=f"Delete {TITLES[0]} forever").click()
            page.get_by_text("Delete it forever? This can't be undone.").wait_for()
            focused = page.evaluate("document.activeElement.textContent")
            assert focused == "Keep", focused  # a stray Enter keeps the chat
            page.wait_for_timeout(300)
            page.screenshot(path=OUT / f"2-delete-one-{name}.png")
            page.get_by_role("button", name="Keep").click()
            page.get_by_role("button", name="Empty trash").click()
            page.get_by_text("Delete all 3 chats forever? This can't be undone.").wait_for()
            focused = page.evaluate("document.activeElement.textContent")
            assert focused == "Keep", focused
            page.get_by_role("button", name="Delete all forever").scroll_into_view_if_needed()
            page.wait_for_timeout(300)
            page.screenshot(path=OUT / f"3-empty-trash-{name}.png")
            page.get_by_role("button", name="Keep").click()
        except Exception:
            page.screenshot(path=OUT / f"FAILED-{name}.png", full_page=True)
            raise
        finally:
            browser.close()


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    home = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / "pictures-home"
    home.mkdir(exist_ok=True)
    url = os.environ["ENZO_DATABASE_URL"]
    env = {**os.environ, "HOME": str(home), "ENZO_PORT": str(PORT), "ENZO_DESKTOP": "0"}
    proc = subprocess.Popen(["uv", "run", "enzo", "serve"], env=env)
    try:
        wait_up(proc)
        auth = {"Authorization": f"Bearer {token(env)}"}
        with httpx.Client(base_url=BASE, headers=auth, timeout=30) as http:
            http.post("/setup/done").raise_for_status()
            asyncio.run(seed(url, http))
            listed = [c["title"] for c in http.get("/conversations/trash").json()]
            print("in the trash:", listed)
            assert sorted(listed) == sorted(TITLES), listed

            def code() -> str:
                return str(http.post("/auth/web-code").raise_for_status().json()["code"])

            if os.environ.get("PICTURES_NO_BROWSER"):
                print("web code:", code())
                return 0
            for mode in ("light", "dark"):
                for phone in (False, True):
                    shoot(code, mode, phone)
    finally:
        proc.terminate()
        proc.wait(timeout=30)
    print("pictures:", sorted(p.name for p in OUT.iterdir()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
