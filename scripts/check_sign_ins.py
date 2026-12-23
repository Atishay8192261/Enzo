"""Try the sign-in of every popular connector, and of Tavily, as far as it goes without an account.

For each address in clients/chat/src/popular.json (hidden ones too), and Tavily's, or those given
as arguments, this runs Enzo's own sign-in code (enzo.connectors.sign_in): find the server's
sign-in service, register Enzo with it, and get its sign-in page. Then it opens that page once,
without following it into a browser, to see that the service accepts the client and the address it
returns to. Nobody signs in, nothing is saved and no browser opens. Registering leaves an unused
"Enzo" client at the service, as any first sign-in does.

    uv run --project server python scripts/check_sign_ins.py [name=url ...]

Exit code 0 when every one is ready to sign in to.
"""

import asyncio
import json
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx2

from enzo.connectors.custom import CustomError, ServerSpec, client_factory, server_of
from enzo.connectors.mcp import McpConnector
from enzo.connectors.sign_in import CALLBACK_PATH, SignIns
from enzo.connectors.tavily import MCP_URL as TAVILY

POPULAR = Path(__file__).parent.parent / "clients" / "chat" / "src" / "popular.json"
CALLBACK = f"http://127.0.0.1:8787{CALLBACK_PATH}"


async def try_one(name: str, url: str) -> tuple[bool, str]:
    spec = ServerSpec(name=name, url=url, sign_in=True)
    sign_ins = SignIns(CALLBACK)
    try:
        attempt = await sign_ins.start(
            spec, lambda auth: McpConnector(server_of(spec), client_factory(spec, None, auth=auth))
        )
        return await page(attempt.url or "")
    except CustomError as exc:
        return False, str(exc)
    finally:
        await sign_ins.close()


async def page(url: str) -> tuple[bool, str]:
    """What the sign-in page answers. A refused client or return address is a 4xx, or a
    redirect that carries an OAuth ``error``."""
    host = urlsplit(url).hostname
    async with httpx2.AsyncClient(timeout=20) as http:
        try:
            answer = await http.get(url)
        except httpx2.HTTPError as exc:
            return False, f"{host}: the sign-in page did not answer ({type(exc).__name__})"
    to = answer.headers.get("location", "")
    error = parse_qs(urlsplit(to).query).get("error")
    if answer.status_code >= 400 or error:
        why = error[0] if error else f"HTTP {answer.status_code}"
        return False, f"{host}: the sign-in page refused Enzo ({why[:80]})"
    return True, f"registered; {host} answered HTTP {answer.status_code}"


async def main(args: list[str]) -> int:
    if args:
        servers = [tuple(a.split("=", 1)) for a in args]
    else:
        servers = [(p["name"], p["url"]) for p in json.loads(POPULAR.read_text(encoding="utf-8"))]
        servers.append(("tavily", TAVILY))
    good = True
    for name, url in servers:
        ok, said = await try_one(name, url)
        good = good and ok
        print(f"{'ok  ' if ok else 'FAIL'} {name:<12} {url}  {said}", flush=True)
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
