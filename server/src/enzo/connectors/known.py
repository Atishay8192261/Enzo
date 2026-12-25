"""The services Enzo itself offers, by the exact address of their own server (ADR 0120).

Pressing Connect for one of these is the whole setup: once signed in, it is added. Any other
address is the user's own find, so its tools are shown first and the user presses Add (ADR 0062).
The apps' list (``clients/chat/src/popular.json``) shows the same ones; a test keeps them equal.
"""

KNOWN: frozenset[str] = frozenset(
    {
        "https://mcp.notion.com/mcp",
        "https://mcp.linear.app/mcp",
        "https://mcp.atlassian.com/v2/mcp",
        "https://mcp.sentry.dev/mcp",
        "https://ai.todoist.net/mcp",
        "https://mcp.stripe.com",
    }
)
