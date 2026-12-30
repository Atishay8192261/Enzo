"""A gateway running as one visitor's Enzo in the hosted demo (``ENZO_DEMO=1``, ADR 0103).

The demo runs on a machine Atishay pays nothing for and shares with other visitors, with his
model key. So a demo Enzo keeps to its own folders: no tool that runs commands, drives a
browser or the desktop, or opens code projects, and no media made on the key. Routes that
connect accounts, add connectors, change what Enzo may reach or open things on the machine
answer 403 instead.
"""

from typing import Any

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from enzo.gateway.origin import CHANGES
from enzo.tools.registry import Tool

#: Toolboxes a demo Enzo leaves out: each reaches past Enzo's own folders or spends on the key.
TOOLBOXES_LEFT_OUT = frozenset({"browser", "computer", "code", "media"})
#: Tools a demo Enzo leaves out: a shell on the shared machine, and the GitHub sign-in on it.
TOOLS_LEFT_OUT = frozenset({"run_command", "look_on_github"})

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
    # A browser sign-in code hands out the visitor's own gateway token: the door signs them in.
    "/auth",
)

NOT_IN_DEMO = (
    "Not available in the demo. Install Enzo to use this: https://github.com/Atishay8192261/Enzo"
)


def kept_in_demo(t: Tool[Any, Any]) -> bool:
    """A tool a demo Enzo may hold. The registry checks every tool with it, whenever it is
    registered, so no toolbox added later reaches past the visitor's own folders."""
    return t.toolbox not in TOOLBOXES_LEFT_OUT and t.name not in TOOLS_LEFT_OUT


def refused(method: str, path: str) -> bool:
    """A change a demo Enzo refuses."""
    if method not in CHANGES:
        return False
    if path.startswith("/playbooks/") and path.endswith("/open"):
        return True
    # The demo answers with the model it was set up with: no visitor picks the most costly one.
    if path.startswith("/conversations/") and path.rstrip("/").endswith("/brain"):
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
