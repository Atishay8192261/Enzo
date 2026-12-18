"""A gateway running as one visitor's Enzo in the hosted demo (``ENZO_DEMO=1``, ADR 0103).

The demo runs on a machine Atishay pays nothing for and shares with other visitors, with his
model key. So a demo Enzo keeps to its own folders: no tool that runs commands, drives a
browser or the desktop, or opens code projects, and no media made on the key. Routes that
connect accounts, add connectors, change what Enzo may reach or open things on the machine
answer 403 instead.
"""

from collections.abc import Iterable
from typing import Any

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from enzo.gateway.origin import CHANGES
from enzo.tools.registry import Tool

#: Toolboxes a demo Enzo leaves out: each reaches past Enzo's own folders or spends on the key.
TOOLBOXES_LEFT_OUT = frozenset({"browser", "computer", "code", "media"})
#: Core tools a demo Enzo leaves out: a shell on the shared machine.
TOOLS_LEFT_OUT = frozenset({"run_command"})

#: Paths whose changes a demo Enzo refuses (prefixes; the web app's ``/api`` is stripped first).
REFUSED = (
    "/connections",
    "/connectors",
    "/logins",
    "/note-folders",
    "/projects",
    "/update",
    "/phone",
    "/voice",
    "/media",
    "/about/open",
    "/persona/open",
)

NOT_IN_DEMO = (
    "Not available in the demo. Install Enzo to use this: https://github.com/Atishay8192261/Enzo"
)


def demo_tools(tools: Iterable[Tool[Any, Any]]) -> list[Tool[Any, Any]]:
    """``tools`` without those a demo Enzo leaves out."""
    return [
        t for t in tools if t.toolbox not in TOOLBOXES_LEFT_OUT and t.name not in TOOLS_LEFT_OUT
    ]


def refused(method: str, path: str) -> bool:
    """A change a demo Enzo refuses."""
    if method not in CHANGES:
        return False
    if path.startswith("/playbooks/") and path.endswith("/open"):
        return True
    return any(path == p or path.startswith(p + "/") for p in REFUSED)


class DemoLimits:
    """Refuses the changes :func:`refused` names, before any route sees them."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and refused(scope["method"], scope["path"]):
            await JSONResponse({"detail": NOT_IN_DEMO}, status_code=403)(scope, receive, send)
            return
        await self.app(scope, receive, send)
