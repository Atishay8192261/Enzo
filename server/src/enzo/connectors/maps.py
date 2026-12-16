"""Google Maps: places, routes and weather through Google's Maps MCP server (ADR 0080).

Google's "Maps Experience agent tools" (formerly Grounding Lite, read 2026-12-15) with the user's
own Maps Platform key, sent as ``X-Goog-Api-Key``. Five tools, all reads. What Google bills as
Pro (the extra place details, more than five places, traffic-aware routes, more than ten stops,
pollen) is left out of what the brain may ask for; ``search_along_route`` is Pro on every call
and is not offered. Every result answers its turn and is never kept: Google's terms forbid
caching or storing Maps content, so only a stub naming its sources is saved (ADR 0080).
"""

from collections.abc import Callable
from typing import Any

import httpx2
import mcp_types
from mcp import Client

from enzo import __version__
from enzo.brain.errors import (
    KeyAdviceError,
    ProviderConnectionError,
    ProviderServerError,
    ProviderTimeoutError,
    RateLimitError,
)
from enzo.connectors.mcp import ClientFactory, McpConnector, McpServer, http_transport
from enzo.tools.registry import Tool

MCP_URL = "https://mapstools.googleapis.com/mcp"
#: Free (Google bills name resolution at no charge): the key check.
RESOLVE_URL = "https://mapstools.googleapis.com/v1:resolveNames"
KEY_HEADER = "X-Goog-Api-Key"
LABEL = "Google Maps"
#: Where a user makes a key and turns the service on.
CONSOLE = "https://console.cloud.google.com/apis/library/mapstools.googleapis.com"

ALLOWED = frozenset(
    {"search_places", "lookup_weather", "compute_routes", "resolve_names", "resolve_maps_urls"}
)
#: Options Google bills as Pro: never offered, so every call stays Essentials (or free).
PRO = {
    "search_places": frozenset({"includeExtendedDetails", "pageSize"}),
    "compute_routes": frozenset({"routingPreference"}),
}
#: More stops than this is Pro.
MOST_STOPS = 10


def _no_pollen(schema: dict[str, Any]) -> dict[str, Any]:
    """Weather and air quality; pollen is Pro."""
    properties = dict(schema.get("properties", {}))
    capabilities = dict(properties.get("capabilities", {}))
    capabilities["items"] = {"type": "string", "enum": ["WEATHER", "AIR_QUALITY"]}
    properties["capabilities"] = capabilities
    return {**schema, "properties": properties}


def _few_stops(schema: dict[str, Any]) -> dict[str, Any]:
    properties = dict(schema.get("properties", {}))
    if "intermediateWaypoints" in properties:
        stops = {**properties["intermediateWaypoints"], "maxItems": MOST_STOPS}
        properties["intermediateWaypoints"] = stops
    return {**schema, "properties": properties}


def _words(args: dict[str, Any], key: str) -> str:
    value = args.get(key)
    return value if isinstance(value, str) else ""


def maps_server() -> McpServer:
    return McpServer(
        name="maps",
        label=LABEL,
        allow=ALLOWED,
        drop=PRO,
        narrow={"lookup_weather": _no_pollen, "compute_routes": _few_stops},
        strict=True,
        login="/login maps",
        activities={
            "search_places": lambda a: (
                f"Finding {_words(a, 'textQuery') or 'places'} on Google Maps"
            ),
            "lookup_weather": lambda _a: "Checking the weather on Google Maps",
            "compute_routes": lambda _a: "Working out a route on Google Maps",
            "resolve_names": lambda _a: "Looking up places on Google Maps",
            "resolve_maps_urls": lambda _a: "Opening Google Maps links",
        },
        # What the user asks about (a place, an address) leaves like a search's words.
        check_reads=True,
        auth_phrases=("api key not valid", "api_key_invalid"),
        unstored=True,
    )


async def maps_tools(
    key: Callable[[], str | None],
    *,
    connect: ClientFactory | None = None,
) -> list[Tool[Any, Any]]:
    """Google Maps tools for the connected key, or none when Maps is not connected."""
    api_key = key()
    if not api_key:
        return []
    info = mcp_types.Implementation(name="enzo", version=__version__)
    factory = connect or (
        lambda: Client(http_transport(MCP_URL, {KEY_HEADER: api_key}), client_info=info)
    )
    return await McpConnector(maps_server(), factory, secrets=(api_key,)).tools()


async def check_maps_key(api_key: str, *, http_client: httpx2.AsyncClient | None = None) -> None:
    """Resolve one well-known name: free, and fails exactly like the tools would."""
    ctx = {"provider": "maps", "model": "-"}
    body = {"queries": [{"text": "Eiffel Tower, Paris"}]}
    headers = {KEY_HEADER: api_key}
    try:
        if http_client is None:
            async with httpx2.AsyncClient(timeout=15) as http:
                response = await http.post(RESOLVE_URL, json=body, headers=headers)
        else:
            response = await http_client.post(RESOLVE_URL, json=body, headers=headers)
    except httpx2.TimeoutException as exc:
        raise ProviderTimeoutError("Google Maps did not answer in time", **ctx) from exc
    except httpx2.HTTPError as exc:
        msg = f"could not reach Google Maps ({type(exc).__name__})"
        raise ProviderConnectionError(msg, **ctx) from exc
    status = response.status_code
    if status == httpx2.codes.BAD_REQUEST and "API_KEY_INVALID" in response.text:
        msg = "Google rejected this key: copy it again from Keys & Credentials"
        raise KeyAdviceError(msg, **ctx)
    if status == httpx2.codes.FORBIDDEN:
        msg = (
            "Google refused this key for Maps: turn on Maps Experience agent tools for its "
            f"project, allow it on the key, and make sure billing is on.\n{CONSOLE}"
        )
        raise KeyAdviceError(msg, **ctx)
    if status == httpx2.codes.TOO_MANY_REQUESTS:
        raise RateLimitError("Google Maps is rate limiting; try again in a few minutes", **ctx)
    if status != httpx2.codes.OK:
        raise ProviderServerError(f"Google Maps answered HTTP {status}", **ctx)
