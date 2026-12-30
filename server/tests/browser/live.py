"""One real browser job with a person watching: does the live view move, and does the job work?

It talks to an Enzo that is already running, on whatever AI that Enzo uses, and opens the test
shop for it. It buys nothing: the shop is this computer's own. ::

    uv run python -m tests.browser.live http://127.0.0.1:8787 PATH_TO_THE_GATEWAY_TOKEN OUT_FOLDER

It prints the AI's name, the pictures a second, the longest time without one and what the shop
saw, and keeps three pictures in OUT_FOLDER to look at.
"""

import argparse
import asyncio
import itertools
import json
import sys
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx2

from tests.browser.shop import Running, serve

ASK = (
    "Use your browser on {url}: put two blue kettles in the cart, then open the checkout page. "
    "Tell me the total. Fill in nothing and order nothing."
)

#: The view passes when no two pictures are further apart: today's app asks every 2 seconds and
#: gets none while a step runs.
MAX_WAIT_S = 2.0


async def events(
    http: httpx2.AsyncClient, path: str, body: dict[str, Any]
) -> AsyncIterator[tuple[str, dict[str, Any]]]:
    async with http.stream("POST", path, json=body) as response:
        response.raise_for_status()
        kind = ""
        async for line in response.aiter_lines():
            if line.startswith("event:"):
                kind = line[6:].strip()
            elif line.startswith("data:"):
                yield kind, json.loads(line[5:])


async def job(http: httpx2.AsyncClient, chat: str, ask: str) -> dict[str, Any]:
    """Send the ask, say yes to opening the browser and no to everything else."""
    path, body = f"/conversations/{chat}/turns", {"message": ask}
    while True:
        cards, done = [], {}
        async for kind, data in events(http, path, body):
            if kind == "tool_finished":
                print(f"  {data['tool']}: {data['status']}")
            elif kind == "approval_needed":
                cards.append(data)
            elif kind == "done":
                done = data
        if not cards:
            return done
        for card in cards:
            yes = card["tool"] == "browser_start"
            print(f"  card: {card['summary']} -> {'yes' if yes else 'no'}")
            answer = f"/conversations/{chat}/approvals/{card['id']}"
            (await http.post(answer, json={"approved": yes})).raise_for_status()
        path, body = f"/conversations/{chat}/resume", {}


async def watch(http: httpx2.AsyncClient, chat: str, seen: list[tuple[float, bytes]]) -> None:
    """Ask as the web app does: again at once after a picture, a little later after none."""
    while True:
        r = await http.get(f"/conversations/{chat}/browser/preview")
        if r.status_code == 200:
            seen.append((time.monotonic(), r.content))
        else:
            await asyncio.sleep(0.25)


async def watched_job(url: str, token: str, shop: Running) -> tuple[dict[str, Any], list[Any]]:
    seen: list[tuple[float, bytes]] = []
    sign = {"Authorization": f"Bearer {token}"}
    async with httpx2.AsyncClient(base_url=url, headers=sign, timeout=600, trust_env=False) as http:
        chat = (await http.post("/conversations", json={})).raise_for_status().json()["id"]
        watching = asyncio.create_task(watch(http, chat, seen))
        try:
            done = await job(http, chat, ASK.format(url=shop.url))
        finally:
            watching.cancel()
    return done, seen


def main(url: str, token: Path, out: Path) -> bool:
    with serve() as shop:
        done, seen = asyncio.run(watched_job(url, token.read_text().strip(), shop))
    print(f"AI: {done.get('model')}\nReply: {done.get('text')}")
    print(f"Shop: cart {shop.record.cart}, orders {shop.record.orders}")
    if len(seen) < 2:
        print("FAILED: no live view")
        return False
    out.mkdir(parents=True, exist_ok=True)
    for n, i in enumerate((0, len(seen) // 2, len(seen) - 1), 1):
        (out / f"live-{n}.jpg").write_bytes(seen[i][1])
    at = [when for when, _ in seen]
    longest = max(b - a for a, b in itertools.pairwise(at))
    pace = (len(seen) - 1) / (at[-1] - at[0])
    print(f"Live view: {len(seen)} pictures, {pace:.1f} a second, longest wait {longest:.1f} s")
    passed = shop.record.cart == {"kettle": 2} and not shop.record.orders and longest < MAX_WAIT_S
    print("PASSED" if passed else "FAILED")
    return passed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("token", type=Path)
    parser.add_argument("out", type=Path)
    a = parser.parse_args()
    sys.exit(0 if main(a.url, a.token, a.out) else 1)
