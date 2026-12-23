import asyncio, os, pathlib, shutil, signal, subprocess, sys, tempfile, time
sys.path.insert(0, "src")
import psutil
from playwright.async_api import async_playwright, BrowserContext
from enzo.browser.session import find_browser, prepare_profile, Browsers, PROFILE_PREFS
b = find_browser(); print(b, psutil.virtual_memory().total // 2**20, "MB", os.cpu_count(), "cpus", "setStorageState:", hasattr(BrowserContext, "set_storage_state"), flush=True)
PAGE = "data:text/html," + "<h1>Shop</h1>" + "<p>item <a href='x'>buy</a></p>" * 300
def rss(marks):
    seen, total, uss = set(), 0, 0
    for p in psutil.process_iter(["cmdline"]):
        try:
            if any(m in " ".join(p.info["cmdline"] or []) for m in marks):
                for q in [p, *p.children(recursive=True)]:
                    if q.pid not in seen:
                        seen.add(q.pid); total += q.memory_info().rss
                        try: uss += q.memory_full_info().uss
                        except psutil.Error: pass
        except psutil.Error: pass
    return f"{len(seen)} processes, rss {total // 2**20} MB, own {uss // 2**20} MB"
async def launch(pw, profile):
    prepare_profile(profile); return await pw.chromium.launch_persistent_context(str(profile), executable_path=b.executable, headless=True, chromium_sandbox=sys.platform == "darwin" or False, args=[])
async def main():
    root = pathlib.Path(tempfile.mkdtemp())
    async with async_playwright() as pw:
        for i in range(5):
            a = time.perf_counter(); c = await launch(pw, root / "warm"); d = time.perf_counter(); await c.close()
            print(f"start {i}: {(d-a)*1000:.0f} ms, close {(time.perf_counter()-d)*1000:.0f} ms", flush=True)
        size = sum(f.stat().st_size for f in (root / "warm").rglob("*") if f.is_file()); a = time.perf_counter(); shutil.copytree(root / "warm", root / "copy", ignore_dangling_symlinks=True); print("profile", size // 2**20, "MB, copy ms", round((time.perf_counter() - a) * 1000))
        open_ = []
        for n in range(4):
            prof = root / f"box{n}"; c = await launch(pw, prof); await c.pages[0].goto(PAGE); open_.append((c, prof)); await asyncio.sleep(1)
            print(n + 1, "separate browsers:", rss([f"--user-data-dir={p}" for _, p in open_]), flush=True)
        for c, _ in open_: await c.close()
        br = await pw.chromium.launch(executable_path=b.executable, headless=True)
        for n in range(4):
            c = await br.new_context(); p = await c.new_page(); await p.goto(PAGE); await asyncio.sleep(1)
            kids = [q for q in psutil.Process().children(recursive=True) if "hrome" in q.name()]; print(n + 1, "contexts in one browser:", len(kids), "processes, rss", sum(q.memory_info().rss for q in kids) // 2**20, "MB", flush=True)
        await br.close()
        # a sign-in moves between boxes
        c = await launch(pw, root / "signin"); await c.add_cookies([dict(name="s", value="1", domain="shop.example", path="/", expires=time.time() + 9e5)]); st = await c.storage_state(indexed_db=True); await c.close(); print("state", str(st)[:120])
    if len(sys.argv) < 2:
        prof = root / "killed"
        h = subprocess.Popen([sys.executable, __file__, "host", str(prof)]); time.sleep(6)
        print("before kill:", rss([f"--user-data-dir={prof}"])); h.send_signal(signal.SIGKILL); h.wait()
        for s in (1, 3, 5): time.sleep(2); print("after Enzo kill -9, +", 2, "s:", rss([f"--user-data-dir={prof}"]), flush=True)
async def host(prof):
    async with async_playwright() as pw: await launch(pw, pathlib.Path(prof)); await asyncio.sleep(600)
asyncio.run(host(sys.argv[2]) if sys.argv[1:2] == ["host"] else main())
