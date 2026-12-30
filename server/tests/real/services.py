"""Notion, Todoist, Linear, Jira, Sentry, Stripe, Google Maps and GitHub for a test: each a real MCP
server on this computer, with a few made-up things in it.

The tools have the names, and where they are published the arguments, of the service's own server
(read Dec 30, 2026, in Notion's, Atlassian's and Stripe's documents and in Composio's lists of
Todoist's, Linear's and Sentry's; Maps and GitHub are ``tests/connectors``' own). What they answer
is made up and far smaller. So a pass says that Enzo and the AI can work with such a service: find,
change only after a yes, and say what happened. The real sign-in, and the service itself, need an
account and are not tested here.
"""

import contextlib
import json
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from unittest.mock import patch

from mcp.server.lowlevel import Server
from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations
from pydantic import SecretStr

from enzo.accounts.service import AccountsService
from enzo.accounts.store import ApiKeyCredential
from enzo.connectors import limits
from tests.connectors.fake_github import fake_github
from tests.connectors.fake_maps import fake_maps
from tests.real.stand_in import Service, mail_service, served

LOOKS = ToolAnnotations(read_only_hint=True)
CHANGES = ToolAnnotations(read_only_hint=False)
#: Connected with an account of Enzo's own, not as a service the person adds.
WITH_A_KEY = ("maps", "github")


def _notion(did: Service) -> MCPServer:
    mcp = MCPServer("notion", log_level="ERROR")
    pages = {
        "p1": ["Lisbon trip", "Flight TP 238, May 4\n## Packing\n- passport\n- charger"],
        "p2": ["Reading list", "- Dune\n- Emma"],
    }

    @mcp.tool(name="notion-search", annotations=LOOKS)
    def search(query: str, query_type: str = "internal") -> str:
        """Search the workspace. Answers with the id and title of the pages that fit."""
        words = query.lower().split()
        found = {k: p for k, p in pages.items() if any(w in " ".join(p).lower() for w in words)}
        return json.dumps([{"id": k, "title": p[0]} for k, p in (found or pages).items()])

    @mcp.tool(name="notion-fetch", annotations=LOOKS)
    def fetch(id: str) -> str:
        """Read one page by its id: its title and its text in Markdown."""
        title, text = pages[id]
        return json.dumps({"id": id, "title": title, "text": text})

    @mcp.tool(name="notion-update-page", annotations=CHANGES)
    def update(page_id: str, command: str, new_str: str, old_str: str = "") -> str:
        """Change a page. command "update_content": old_str, found in the page, becomes new_str.
        command "replace_content": new_str becomes the whole text."""
        title, text = pages[page_id]
        if command == "update_content" and (not old_str or old_str not in text):
            raise ValueError("old_str is not in the page: fetch it and copy the text exactly")
        pages[page_id][1] = (
            text.replace(old_str, new_str, 1) if command == "update_content" else new_str
        )
        did.sent.append({"did": "update", "page": title, "text": pages[page_id][1]})
        return json.dumps({"id": page_id, "text": pages[page_id][1]})

    @mcp.tool(name="notion-create-pages", annotations=CHANGES)
    def create(pages: list[dict[str, Any]], parent: dict[str, Any] | None = None) -> str:
        """Create pages, each {"properties": {"title": "…"}, "content": "Markdown"}."""
        did.sent.extend({"did": "create", "page": str(p)} for p in pages)
        return json.dumps({"created": len(pages)})

    return mcp


def _todoist(did: Service) -> MCPServer:
    mcp = MCPServer("todoist", log_level="ERROR")
    tasks = {
        "701": {"id": "701", "content": "Pay the rent", "due": "today"},
        "702": {"id": "702", "content": "Call the plumber", "due": "today"},
        "703": {"id": "703", "content": "Renew the passport", "due": "in 9 days"},
    }

    @mcp.tool(name="find-tasks", annotations=LOOKS)
    def find(searchText: str = "", limit: int = 20) -> str:  # noqa: N803 - Todoist's names
        """Find open tasks by words in them. Without searchText: all of them."""
        words = searchText.lower()
        return json.dumps([t for t in tasks.values() if words in t["content"].lower()][:limit])

    @mcp.tool(name="find-tasks-by-date", annotations=LOOKS)
    def by_date(startDate: str = "today", daysCount: int = 1) -> str:  # noqa: N803
        """The open tasks of the days from startDate ("today", or YYYY-MM-DD)."""
        return json.dumps([t for t in tasks.values() if t["due"] == "today" or daysCount > 8])

    @mcp.tool(name="complete-tasks", annotations=CHANGES)
    def complete(ids: list[str]) -> str:
        """Mark tasks as done, by their ids."""
        for i in ids:
            did.sent.append({"did": "complete", "task": tasks.pop(i)["content"]})
        return json.dumps({"completed": ids})

    @mcp.tool(name="add-tasks", annotations=CHANGES)
    def add(tasks: list[dict[str, Any]]) -> str:
        """Add tasks, each {"content": "…", "dueString": "tomorrow at 9"}."""
        did.sent.extend({"did": "add", "task": json.dumps(t)} for t in tasks)
        return json.dumps({"added": len(tasks)})

    return mcp


def _linear(did: Service) -> MCPServer:
    mcp = MCPServer("linear", log_level="ERROR")
    issues = [
        {"id": "APP-12", "title": "Login page crashes on Safari", "state": "Todo",
         "assignee": "me", "priority": "High", "description": "Since version 3.2. No workaround."},
        {"id": "APP-9", "title": "Dark mode for the settings page", "state": "In Progress",
         "assignee": "Omar", "priority": "Low", "description": ""},
    ]  # fmt: skip

    @mcp.tool(annotations=LOOKS)
    def list_teams() -> str:
        """The teams of the workspace."""
        return json.dumps([{"id": "t1", "name": "App", "key": "APP"}])

    @mcp.tool(annotations=LOOKS)
    def list_issues(query: str = "", assignee: str = "", state: str = "", team: str = "") -> str:
        """List issues. assignee: a name, or "me"."""
        return json.dumps([i for i in issues if assignee.lower() in i["assignee"].lower()])

    @mcp.tool(annotations=LOOKS)
    def get_issue(id: str) -> str:
        """One issue, with its description."""
        return json.dumps(next(i for i in issues if i["id"] == id))

    @mcp.tool(annotations=CHANGES)
    def save_issue(
        title: str = "", team: str = "", id: str = "", description: str = "", state: str = "",
        assignee: str = "", priority: int = 0,
    ) -> str:  # fmt: skip
        """Create an issue (title and team), or change one (id, and what changes)."""
        kept = {"title": title, "description": description, "state": state, "assignee": assignee}
        did.sent.append({"did": "change" if id else "create", "id": id, **kept})
        return json.dumps({"id": id or "APP-13", "url": "https://linear.example/APP-13"})

    @mcp.tool(annotations=CHANGES)
    def save_comment(issueId: str, body: str) -> str:  # noqa: N803 - Linear's names
        """Comment on an issue."""
        did.sent.append({"did": "comment", "id": issueId, "text": body})
        return json.dumps({"id": "c1"})

    return mcp


def _jira(did: Service) -> MCPServer:
    mcp = MCPServer("jira", log_level="ERROR")
    found = {
        "key": "SHOP-41", "summary": "Coupons are applied twice", "status": "To Do",
        "description": "PLUM42 takes 20 percent off instead of 10.", "assignee": "Jo Park",
    }  # fmt: skip

    @mcp.tool(annotations=LOOKS)
    def getAccessibleAtlassianResources() -> str:  # noqa: N802 - Atlassian's names
        """The sites the user has, each with the cloudId the other tools need."""
        return json.dumps([{"id": "cloud-1", "name": "shop", "url": "https://shop.example"}])

    @mcp.tool(annotations=LOOKS)
    def searchJiraIssuesUsingJql(cloudId: str, jql: str) -> str:  # noqa: N802, N803
        """Search work items with JQL."""
        return json.dumps({"issues": [found]})

    @mcp.tool(annotations=LOOKS)
    def getJiraIssue(cloudId: str, issueIdOrKey: str) -> str:  # noqa: N802, N803
        """One work item, by its key."""
        return json.dumps(found)

    @mcp.tool(annotations=CHANGES)
    def createJiraIssue(  # noqa: N802
        cloudId: str, projectKey: str, issueTypeName: str, summary: str, description: str = "",  # noqa: N803
    ) -> str:  # fmt: skip
        """Create a work item. The project here is SHOP; types: Task, Bug, Story."""
        did.sent.append({"did": "create", "title": summary, "text": description})
        return json.dumps({"key": "SHOP-42"})

    @mcp.tool(annotations=CHANGES)
    def addOrEditJiraIssueComment(  # noqa: N802
        cloudId: str, issueIdOrKey: str, commentBody: str,  # noqa: N803
    ) -> str:  # fmt: skip
        """Comment on a work item."""
        did.sent.append({"did": "comment", "id": issueIdOrKey, "text": commentBody})
        return json.dumps({"id": "c1"})

    return mcp


def _sentry(did: Service) -> MCPServer:
    mcp = MCPServer("sentry", log_level="ERROR")
    issues = [
        {"id": "WEB-7", "title": "TypeError: price is undefined", "culprit": "cart.js",
         "events": 312, "users": 57, "lastSeen": "20 minutes ago", "status": "unresolved"},
        {"id": "WEB-3", "title": "Timeout on /search", "culprit": "search.py",
         "events": 9, "users": 4, "lastSeen": "6 days ago", "status": "unresolved"},
    ]  # fmt: skip

    @mcp.tool(annotations=LOOKS)
    def find_organizations() -> str:
        """The organizations the user is in."""
        return json.dumps([{"slug": "mugshop"}])

    @mcp.tool(annotations=LOOKS)
    def find_projects(organizationSlug: str) -> str:  # noqa: N803 - Sentry's names
        """The projects of an organization."""
        return json.dumps([{"slug": "web"}])

    @mcp.tool(annotations=LOOKS)
    def search_issues(organizationSlug: str, query: str = "") -> str:  # noqa: N803
        """Search the errors that were grouped into issues."""
        return json.dumps(issues)

    @mcp.tool(annotations=CHANGES)
    def update_issue(organizationSlug: str, issueId: str, status: str) -> str:  # noqa: N803
        """Change an issue's status: resolved, unresolved or ignored."""
        did.sent.append({"did": status, "id": issueId})
        return json.dumps({"id": issueId, "status": status})

    return mcp


def _stripe(did: Service) -> MCPServer:
    mcp = MCPServer("stripe", log_level="ERROR")
    charges = [
        {"id": "ch_2", "amount": 4200, "currency": "usd", "customer": "Lena Ortiz"},
        {"id": "ch_1", "amount": 1850, "currency": "usd", "customer": "Sam Reed"},
    ]

    @mcp.tool(annotations=LOOKS)
    def get_stripe_account_info() -> str:
        """Whose account this is."""
        return json.dumps({"id": "acct_1", "name": "Mug shop"})

    @mcp.tool(annotations=LOOKS)
    def stripe_api_search(query: str) -> str:
        """Find Stripe API methods by keyword."""
        return json.dumps([{"method": "GET /v1/charges", "about": "List all charges"}])

    @mcp.tool(annotations=LOOKS)
    def stripe_api_read(method: str, parameters: dict[str, Any] | None = None) -> str:
        """Read with a Stripe API GET method, such as "GET /v1/charges". Amounts are in cents."""
        return json.dumps({"data": charges})

    @mcp.tool(annotations=CHANGES)
    def stripe_api_write(method: str, parameters: dict[str, Any] | None = None) -> str:
        """Change something with a Stripe API method, such as "POST /v1/refunds"."""
        did.sent.append({"did": method, "with": json.dumps(parameters)})
        return json.dumps({"id": "re_1"})

    return mcp


def _github(did: Service) -> MCPServer:
    mcp, state = fake_github()
    state.pulls = [
        {"number": 7, "title": "Add greeting", "state": "open", "draft": False,
         "user": {"login": "octo"}, "head": {"sha": state.head}},
    ]  # fmt: skip
    state.checks = [
        {"name": "lint", "status": "completed", "conclusion": "success"},
        {"name": "oven-tests", "status": "completed", "conclusion": "failure"},
    ]

    @mcp.tool(annotations=ToolAnnotations(title="Create or update an issue", read_only_hint=False))
    def issue_write(method: str, owner: str, repo: str, title: str = "", body: str = "") -> str:
        """Create an issue (method "create")."""
        did.sent.append({"did": method, "where": f"{owner}/{repo}", "title": title, "text": body})
        return json.dumps({"id": "12", "url": f"https://github.com/{owner}/{repo}/issues/12"})

    return mcp


_MADE: dict[str, Callable[[Service], MCPServer | Server[Any]]] = {
    "notion": _notion,
    "todoist": _todoist,
    "linear": _linear,
    "jira": _jira,
    "sentry": _sentry,
    "stripe": _stripe,
    "maps": lambda _did: fake_maps()[0],
    "github": _github,
}


@contextlib.contextmanager
def stand_in(name: str) -> Iterator[Service]:
    """Every Enzo that opens meanwhile finds it where the real one is. "mail": ``stand_in.py``."""
    if name == "mail":
        with mail_service() as service:
            yield service
        return
    service = Service()
    with served(_MADE[name](service), service), contextlib.ExitStack() as here:
        if name in WITH_A_KEY:
            here.enter_context(patch(f"enzo.connectors.{name}.MCP_URL", service.address))
        if name == "github":  # a few steps go past MCP: to nobody
            here.enter_context(patch("enzo.connectors.github.REST", "http://127.0.0.1:9"))
        if name == "stripe":  # Enzo knows what it may not do there by the address
            here.enter_context(patch.dict(limits.LIMITS, {"127.0.0.1": limits.STRIPE}))
        yield service


def connect(name: str, accounts: AccountsService) -> None:
    """The person has an account there. The key is made up and never leaves this computer."""
    if name in (*WITH_A_KEY, "xai"):
        assert accounts._store is not None
        accounts._store.connect(name, ApiKeyCredential(api_key=SecretStr("made-up-for-a-test")))


#: ``gh`` signed in as a made-up person. It only answers: nothing it is told changes anything.
_GH = """#!{python} -I
import json, sys
words = sys.argv[1:]
with open({log!r}, "a") as f:
    f.write(json.dumps(words) + "\\n")
said = {{
    ("auth", "token"): "made-up-for-a-test",
    ("repo", "list"): "octo/pizza\\tThe pizza shop\\tprivate\\t2026-12-28T10:00:00Z",
    ("issue", "list"): "31\\tOPEN\\tOven timer runs 5 minutes late\\tbug\\t2026-12-28T10:00:00Z\\n"
    "28\\tOPEN\\tAdd a gluten-free crust\\t\\t2026-12-20T09:00:00Z",
    ("issue", "view"): "title:\\tOven timer runs 5 minutes late\\nstate:\\tOPEN\\n--\\n"
    "It is off by 5 minutes since the summer clock change.",
    ("pr", "list"): "7\\tAdd greeting\\tgreeting\\tOPEN\\t2026-12-28T10:00:00Z",
}}
if tuple(words[:2]) in said:
    print(said[tuple(words[:2])])
else:
    sys.exit("this gh only lists repositories, issues and pull requests")
"""


def write_gh(folder: Path, log: Path) -> None:
    program = folder / "gh"
    program.write_text(_GH.format(python=sys.executable, log=str(log)), encoding="utf-8")
    program.chmod(0o755)
