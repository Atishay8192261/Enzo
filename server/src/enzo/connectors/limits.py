"""Services Enzo only reads when it signs in to them (ADR 0115).

Some hosted MCP servers offer tools that move money or start paid work beside the ones that read.
Signing in gives Enzo all of them at once, so for these services Enzo keeps an allow list: a tool
that is not on it is never listed, and never sent if something calls it by name. A tool the service
adds later is blocked until someone adds it here.

The list goes by the server's address, not by the button or the name the user gave it, so adding
the same address by hand with a sign-in is limited too. A key the user made and pasted is theirs to
limit at the service, and stays as it was (ADR 0062).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit


@dataclass(frozen=True, slots=True)
class Limit:
    allow: frozenset[str]
    #: Said when the user sees its tools, before adding it.
    note: str


#: docs.stripe.com/mcp, read 2026-12-22. Left out: ``stripe_api_write`` (every change, refunds
#: included), the Treasury tools that move money, Atlas, and the planner and feedback tools.
STRIPE = Limit(
    allow=frozenset(
        {
            "stripe_api_read",
            "stripe_api_search",
            "stripe_api_details",
            "get_stripe_account_info",
            "stripe_analytics",
            "search_stripe_documentation",
        }
    ),
    note="Enzo can only read here: it can't refund, charge, send money or change anything.",
)

#: github.com/huggingface/hf-mcp-server, read 2026-12-22: ``hf_fs`` only reads (``hf_fs_write`` is
#: the one that writes). Left out: Jobs and Sandboxes (billed by the minute), making and writing
#: repositories, and Spaces, which run other people's code.
HUGGING_FACE = Limit(
    allow=frozenset(
        {
            "hf_fs",
            "hub_repo_search",
            "hub_repo_details",
            "hf_doc_search",
            "hf_doc_fetch",
            "paper_search",
            "space_search",
        }
    ),
    note="Enzo can only search and read the Hub: no Jobs, Sandboxes, Spaces or repository changes.",
)

LIMITS: Mapping[str, Limit] = {
    "mcp.stripe.com": STRIPE,
    "huggingface.co": HUGGING_FACE,
    "hf.co": HUGGING_FACE,
}


def limit_for(url: str | None) -> Limit | None:
    """The limit for a server at this address, or None."""
    host = (urlsplit(url).hostname or "").rstrip(".") if url else ""
    return next((v for k, v in LIMITS.items() if host == k or host.endswith(f".{k}")), None)
