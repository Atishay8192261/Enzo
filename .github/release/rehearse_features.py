"""Everything the installed Enzo does with a package, done once, with only what the install brought.

The server's tests run with the development packages beside Enzo, so they cannot see a package
missing from an install. This runs in the installed copy: it imports every module of Enzo, then
makes and reads each kind of document, recording, picture, web page, vault and sign-in token,
answers with the search model, and drives this computer's own browser.

Run with the installed Enzo's Python. ENZO_RELEASE_BASE names where the search model comes from;
``--no-browser`` and ``--no-model`` leave those two out.
"""

import asyncio
import functools
import http.server
import importlib
import io
import pkgutil
import sys
import tempfile
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path

import enzo

WORDS = "Prefers the aisle seat on flights."
MARKDOWN = f"# Trip\n\n{WORDS} Café, Ελλάδα.\n\n- one\n- two\n\n| a | b |\n|---|---|\n| 1 | 2 |\n"
PARAGRAPHS = (
    "The flight leaves San Jose early in the morning and lands in Boston before dinner, so there "
    "is time to pick up the keys and walk along the river before the shops close for the day.",
    "On Saturday the plan is a slow breakfast, then the museum by the harbour, which opens at ten "
    "and is quiet until noon. Tickets are cheaper when they are bought online the evening before.",
    "The way back is by train along the coast. It takes longer than the bus, but the seats are "
    "wide, there is a table for the laptop, and the view after Providence is worth the hour.",
)
PAGE = (
    f"<html><head><title>Trip</title></head><body><nav>menu</nav><article><h1>Trip</h1>"
    f"<p id=seat>{WORDS}</p>{''.join(f'<p>{p}</p>' for p in PARAGRAPHS)}</article></body></html>"
)


def no_images(_id: str) -> bytes:
    raise AssertionError("no pictures here")


def every_module() -> str:
    """Each one imports. Desktop control is per system: the other system's modules may not."""
    other = ("x11", "atspi") if sys.platform == "darwin" else ("mac",)
    found = 0
    for module in pkgutil.walk_packages(enzo.__path__, "enzo."):
        last = module.name.rsplit(".", 1)[1]
        if (
            ".migrations" in module.name
            or module.name.startswith("enzo.desktop.")
            and (last.endswith(other))
        ):
            continue
        importlib.import_module(module.name)
        found += 1
    return f"{found} modules"


def documents(folder: Path) -> str:
    from enzo.documents.deck import Deck, Slide, pptx
    from enzo.documents.markdown import read_markdown
    from enzo.documents.pdf import pdf
    from enzo.documents.read import document_text
    from enzo.documents.word import word

    content = read_markdown(MARKDOWN)
    made = {
        "trip.pdf": pdf(content, no_images),
        "trip.docx": word(content, no_images),
        "trip.pptx": pptx(
            Deck(title="Trip", slides=[Slide(title="Seat", bullets=[WORDS])]), no_images
        ),
    }
    for name, data in made.items():
        (folder / name).write_bytes(data)
        text = " ".join(document_text(folder / name).text.split())
        assert WORDS in text, (name, text)
    return ", ".join(made)


def recordings(folder: Path) -> str:
    import av
    import numpy as np

    from enzo.recordings import audio

    codecs = {
        "wav": "pcm_s16le", "mp3": "libmp3lame", "m4a": "aac", "flac": "flac", "ogg": "libopus",
        "webm": "libopus",
    }  # fmt: skip
    t = np.arange(48_000 * 3) / 48_000
    sound = (np.sin(2 * np.pi * 440 * t) * 12_000).astype(np.int16)[None, :]
    for kind, codec in codecs.items():
        path = folder / f"call.{kind}"
        with av.open(str(path), "w") as out:
            stream = out.add_stream(codec, rate=48_000, layout="mono")
            frame = av.AudioFrame.from_ndarray(sound, format="s16", layout="mono")
            frame.sample_rate = 48_000
            fit = av.AudioResampler(stream.format, "mono", 48_000, stream.frame_size or None)
            for ready in (*fit.resample(frame), *fit.resample(None)):
                out.mux(stream.encode(ready))
            out.mux(stream.encode(None))
        assert 2.5 < audio.length(path) < 3.5, (kind, audio.length(path))
        ((start, piece),) = audio.pieces(path)
        assert start == 0 and piece[:4] == b"RIFF", kind
    return ", ".join(codecs)


def pictures(_folder: Path) -> str:
    from PIL import Image

    from enzo.images.store import clean

    kinds = ("PNG", "JPEG", "WEBP", "GIF")
    for kind in kinds:
        raw = io.BytesIO()
        Image.new("RGB", (64, 48), "teal").save(raw, kind)
        assert clean(raw.getvalue())[2:4] == (64, 48), kind
    return ", ".join(kinds)


def web_pages(_folder: Path) -> str:
    from enzo.hooks.sources import _select
    from enzo.tools.web import main_text

    title, text = main_text("https://example.com/trip", "text/html", PAGE.encode())
    assert title == "Trip" and WORDS in text and "menu" not in text, (title, text)
    assert _select(PAGE.encode(), "#seat") == WORDS
    return "main text, one element"


def secrets(folder: Path) -> str:
    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa

    from enzo.accounts.vault import EncryptedFileVault, KeyringVault, generate_key, parse_key
    from enzo.logins import LoginVault

    key = parse_key(generate_key())
    EncryptedFileVault(folder / "vault", key).set("made-up", "value")
    assert EncryptedFileVault(folder / "vault", key).get("made-up") == "value"
    assert KeyringVault
    logins = LoginVault(folder / "logins")
    logins.setup("a made-up passphrase")
    assert logins.unlocked
    signer = rsa.generate_private_key(65537, 2048)
    token = jwt.encode({"sub": "someone"}, signer, algorithm="RS256")
    assert jwt.decode(token, signer.public_key(), algorithms=["RS256"]) == {"sub": "someone"}
    return "keys, logins, sign-in tokens"


def search_model(folder: Path) -> str:
    from enzo.semantic import LocalEmbedder

    async def run() -> list[float]:
        model = LocalEmbedder(folder / "models")
        assert await model.prepare(), model.problem
        ask, near, far = await model.embed(
            ["Where do I like to sit on a plane?", WORDS, "The oven needs a new door."], use="query"
        )
        return [sum(a * b for a, b in zip(ask, other, strict=True)) for other in (near, far)]

    near, far = asyncio.run(run())
    assert near > 0.3 > far, (near, far)
    return f"the right note scores {near:.2f}, the wrong one {far:.2f}"


def browser(folder: Path) -> str:
    """Enzo's own browser code on this computer's Chrome, on a page served here."""
    from enzo.browser.session import find_browser
    from playwright.sync_api import sync_playwright

    launch = find_browser()
    assert launch is not None, "no Chrome, Edge or Chromium on this computer"
    (folder / "page.html").write_text(PAGE, encoding="utf-8")
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(folder))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with sync_playwright() as driver:
        window = driver.chromium.launch(executable_path=launch.executable, headless=True)
        page = window.new_page()
        page.goto(f"http://127.0.0.1:{server.server_port}/page.html")
        seen = page.locator("body").aria_snapshot(mode="ai")
        window.close()
    server.shutdown()
    assert WORDS in seen and "[ref=" in seen, seen
    return launch.label


CHECKS: tuple[Callable[[Path], str], ...] = (
    documents, recordings, pictures, web_pages, secrets, search_model, browser,
)  # fmt: skip


def main(argv: list[str]) -> None:
    skipped = {"--no-browser": browser, "--no-model": search_model}
    left_out = [skipped[a] for a in argv]
    started = time.monotonic()
    print(f"every module: {every_module()} ({time.monotonic() - started:.1f} s)")
    for check in CHECKS:
        name = check.__name__.replace("_", " ")
        if check in left_out:
            print(f"{name}: left out")
            continue
        started = time.monotonic()
        with tempfile.TemporaryDirectory(prefix=f"enzo-{uuid.uuid4().hex[:6]}-") as folder:
            print(f"{name}: {check(Path(folder))} ({time.monotonic() - started:.1f} s)")


if __name__ == "__main__":
    main(sys.argv[1:])
