"""GitHub connector (issue #2, spec §8): GitHub's hosted MCP server plus direct REST tools.

Setup and operations: docs/connectors/github.md. Auth: a fine-grained personal access token the
user connects with ``/login github``; it is checked against ``GET /user`` and kept in the vault.

- MCP: GitHub's hosted server (no install). Only the toolsets Enzo needs, lockdown mode on
  (hides public issue text from people without push access, a best-effort injection filter),
  and an allowlist of tools.
- Merging is made exact before the user is asked: Enzo reads the pull request, pins the merge to
  its current head commit (``expectedHeadSha``) and shows the diff. If the PR changes before the
  approval, Enzo asks again; if it changes after, GitHub refuses the merge.
- Branch deletion, release creation and one-step PR review submission use the REST API with the
  same token. All need approval; the default branch is never deleted.
"""

import inspect
import json
from collections.abc import Awaitable, Callable
from functools import partial
from typing import Any, Literal, Self
from urllib.parse import quote

import httpx2
import mcp_types
from mcp import Client
from pydantic import BaseModel, ConfigDict, Field, model_validator

from enzo import __version__
from enzo.accounts.revoke import REQUEST_TIMEOUT
from enzo.brain.errors import (
    AuthError,
    BrainError,
    ProviderConnectionError,
    ProviderServerError,
    ProviderTimeoutError,
    RateLimitError,
)
from enzo.connectors.mcp import (
    Bearer,
    CallFn,
    ClientFactory,
    ConnectorError,
    McpConnector,
    McpServer,
    http_transport,
    may_be_done,
    never_sent,
    unreachable,
)
from enzo.tools.registry import Outgoing, Prepared, Tool, tool

MCP_URL = "https://api.githubcopilot.com/mcp/"
REST = "https://api.github.com"
#: Where a user sees and changes which repositories a GitHub App reaches.
INSTALLATIONS_URL = "https://github.com/settings/installations"
#: How the token of someone signed in with a GitHub App begins.
_FROM_APP = "ghu_"
#: The version GitHub selects by default (checked 2026-11-18 via X-GitHub-Api-Version-Selected).
API_VERSION = "2022-11-28"
MAX_DIFF_CHARS = 20_000

#: Non-secret MCP headers (docs: github/github-mcp-server docs/remote-server.md, read 2026-11-18).
MCP_HEADERS = {
    "X-MCP-Toolsets": "context,repos,issues,pull_requests,actions",
    "X-MCP-Lockdown": "true",
}

#: What Enzo exposes (issue #2): read and write repos, issues, PRs, CI. Nothing that deletes a
#: repository or files, forks, or changes settings.
ALLOWED = frozenset(
    {
        "get_me",
        "get_file_contents",
        "list_branches",
        "create_branch",
        "create_or_update_file",
        "push_files",
        "list_commits",
        "get_commit",
        "create_repository",
        "list_issues",
        "issue_read",
        "issue_write",
        "search_issues",
        "add_issue_comment",
        "list_pull_requests",
        "pull_request_read",
        "create_pull_request",
        "update_pull_request",
        "merge_pull_request",
        "add_reply_to_pull_request_comment",
        "actions_list",
        "actions_get",
        "get_job_logs",
        "list_releases",
        "list_tags",
    }
)


#: What changes something always asks, whatever GitHub marks it as.
WRITES = frozenset(
    {
        "create_branch",
        "create_or_update_file",
        "push_files",
        "create_repository",
        "issue_write",
        "add_issue_comment",
        "create_pull_request",
        "update_pull_request",
        "merge_pull_request",
        "add_reply_to_pull_request_comment",
    }
)


async def pin_merge(args: dict[str, Any], call: CallFn) -> tuple[dict[str, Any], str | None]:
    """Pin a merge to the PR's current head and show what it lands (§12.3)."""
    where = {"owner": args["owner"], "repo": args["repo"], "pullNumber": args["pullNumber"]}
    raw = (await call("pull_request_read", {"method": "get", **where})).text
    try:
        pr = json.loads(raw)
        head = pr["head"]["sha"]
        title = pr.get("title", "")
    except (ValueError, KeyError, TypeError) as exc:
        msg = "could not read the pull request's head commit, so the merge was not prepared"
        raise ConnectorError(msg) from exc
    asked = args.get("expectedHeadSha")
    if asked and asked != head:
        msg = f"the pull request changed (head is now {head[:12]}, not {str(asked)[:12]})"
        raise ConnectorError(msg)
    diff = _unwrap_diff((await call("pull_request_read", {"method": "get_diff", **where})).text)
    cut = len(diff) > MAX_DIFF_CHARS
    detail = (
        f'Merging "{title}" at commit {head[:12]} into its base.\n\n'
        f"{diff[:MAX_DIFF_CHARS]}"
        + (
            f"\n… diff cut at {MAX_DIFF_CHARS} characters; the merge includes all of it."
            if cut
            else ""
        )
    )
    return {**args, "expectedHeadSha": head}, detail


def _unwrap_diff(raw: str) -> str:
    """GitHub's server sends ``{"diff": "..."}`` (seen live 2026-11-18); plain text works too."""
    try:
        data = json.loads(raw)
    except ValueError:
        return raw
    diff = data.get("diff") if isinstance(data, dict) else None
    return diff if isinstance(diff, str) else raw


#: The fine-grained token permission each tool needs, from GitHub's "Permissions required for
#: fine-grained personal access tokens" page (read 2026-12-02).
_PERMISSIONS = {
    **dict.fromkeys(
        ("get_file_contents", "list_branches", "list_commits", "get_commit", "list_releases"),
        "Contents: read",
    ),
    **dict.fromkeys(
        ("create_branch", "create_or_update_file", "push_files", "merge_pull_request"),
        "Contents: read and write",
    ),
    **dict.fromkeys(("list_issues", "issue_read", "search_issues"), "Issues: read"),
    **dict.fromkeys(("issue_write", "add_issue_comment"), "Issues: read and write"),
    **dict.fromkeys(("list_pull_requests", "pull_request_read"), "Pull requests: read"),
    **dict.fromkeys(
        ("create_pull_request", "update_pull_request", "add_reply_to_pull_request_comment"),
        "Pull requests: read and write",
    ),
    **dict.fromkeys(("actions_list", "actions_get", "get_job_logs"), "Actions: read"),
}


def explain_refusal(tool_name: str, args: dict[str, Any], text: str) -> str | None:
    """A token refusal in plain words: the permission the token lacks (#88)."""
    if "not accessible by personal access token" not in text.lower():
        return None
    method = args.get("method")
    if tool_name == "pull_request_read" and method == "get_check_runs":
        # GitHub's docs: check runs are readable only with GitHub App tokens (read 2026-12-02).
        return (
            "GitHub does not let fine-grained tokens read check runs. Read the pull request's "
            "commit status instead (the token needs Commit statuses: read), and its GitHub "
            "Actions runs for the branch (Actions: read)."
        )
    needed = "Commit statuses: read" if method == "get_status" else _PERMISSIONS.get(tool_name)
    where = "/".join(str(args[k]) for k in ("owner", "repo") if k in args) or "this repository"
    lacks = f"the {needed} permission" if needed else "a permission this needs"
    return (
        f"The GitHub token lacks {lacks} for {where}. Add it to the token on GitHub (Settings → "
        "Developer settings → Fine-grained tokens), then try again."
    )


def explain_app_refusal(
    install_url: str, tool_name: str, args: dict[str, Any], text: str
) -> str | None:
    """A refusal of Enzo's GitHub App in plain words (ADR 0113): it reaches only the repositories
    it was given, and GitHub answers "not found" for a private one it was not."""
    lowered = text.lower()
    if "owner" not in args or "repo" not in args:
        return None
    where = f"{args['owner']}/{args['repo']}"
    add = f"The user adds it at {install_url}. In an organization, an owner may have to approve it."
    if "not accessible by integration" in lowered:
        needed = _PERMISSIONS.get(tool_name)
        lacks = f" ({needed})" if needed else ""
        return f"Enzo may not do this in {where}{lacks}. {add}"
    if "404" in lowered or "not found" in lowered:
        return f"This is not there, or Enzo was not given {where}: GitHub does not say which. {add}"
    return None


def github_server(install_url: str | None = None) -> McpServer:
    """``install_url``: signed in with Enzo's GitHub App, whose repositories the user picks there.
    The App may not create repositories: that needs the right to administer them all."""
    return McpServer(
        name="github",
        label="GitHub",
        allow=ALLOWED - {"create_repository"} if install_url else ALLOWED,
        writes=WRITES,
        prepare={"merge_pull_request": pin_merge},
        explain=partial(explain_app_refusal, install_url) if install_url else explain_refusal,
    )


type TokenProvider = Callable[[], str | Awaitable[str | None] | None]


async def _resolve(token: TokenProvider) -> str | None:
    value = token()
    if inspect.isawaitable(value):
        return await value
    return value


def mcp_headers(token: str) -> dict[str, str]:
    return {**MCP_HEADERS, "Authorization": f"Bearer {token}"}


async def github_tools(
    token: TokenProvider,
    http: httpx2.AsyncClient,
    *,
    connect: ClientFactory | None = None,
    install_url: str | None = None,
) -> list[Tool[Any, Any]]:
    """All GitHub tools for the connected token, or none when GitHub is not connected."""
    if not await _resolve(token):
        return []
    info = mcp_types.Implementation(name="enzo", version=__version__)

    async def require_token() -> str:
        resolved = await _resolve(token)
        if not resolved:
            msg = "GitHub is not connected: run /login github"
            raise AuthError(msg, provider="github", model="")
        return resolved

    async def ready() -> None:
        try:
            await require_token()
        except AuthError as exc:
            raise ConnectorError(str(exc), stop="auth") from exc
        except RateLimitError as exc:
            raise ConnectorError(str(exc), stop="rate_limited", status=429, temporary=True) from exc
        except BrainError as exc:
            msg = f"could not reach GitHub to renew the sign-in ({exc.kind}); nothing was done"
            raise ConnectorError(msg, temporary=True) from exc

    auth = Bearer(require_token)
    factory = connect or (
        lambda: Client(
            http_transport(MCP_URL, MCP_HEADERS, auth=auth),
            client_info=info,
        )
    )
    return [
        *await McpConnector(
            github_server(install_url), factory, ready=ready, secrets=auth.sent
        ).tools(),
        *rest_tools(token, http),
    ]


async def github_login(api_key: str, *, http_client: httpx2.AsyncClient | None = None) -> str:
    """Validate a GitHub token against GET /user and return the authenticated login."""
    ctx = {"provider": "github", "model": "-"}
    try:
        response = await _request(http_client, api_key, "GET", "/user")
    except httpx2.TimeoutException as exc:
        raise ProviderTimeoutError("GitHub did not answer in time", **ctx) from exc
    except httpx2.HTTPError as exc:
        raise ProviderConnectionError(
            f"could not reach GitHub ({type(exc).__name__})", **ctx
        ) from exc
    if response.status_code in (401, 403):
        if response.headers.get("x-ratelimit-remaining") == "0":
            raise RateLimitError("GitHub is rate limiting this token", **ctx)
        raise AuthError("GitHub rejected this token", **ctx)
    if response.status_code == 429:
        raise RateLimitError("GitHub is rate limiting this token", **ctx)
    if response.status_code != 200:
        raise ProviderServerError(f"GitHub answered HTTP {response.status_code}", **ctx)
    try:
        body = response.json()
    except ValueError as exc:
        raise ProviderServerError("GitHub returned invalid JSON for /user", **ctx) from exc
    login = body.get("login") if isinstance(body, dict) else None
    if not isinstance(login, str) or not login.strip():
        raise ProviderServerError("GitHub /user response had no login", **ctx)
    return login.strip()


async def app_installed(token: str, http_client: httpx2.AsyncClient) -> bool | None:
    """Whether the user gave Enzo's GitHub App any account's repositories. None: GitHub did not
    say, which is never a reason to call the sign-in incomplete."""
    try:
        response = await _request(http_client, token, "GET", "/user/installations?per_page=1")
        body = response.json() if response.status_code == httpx2.codes.OK else None
    except (httpx2.HTTPError, ValueError):
        return None
    total = body.get("total_count") if isinstance(body, dict) else None
    return total > 0 if isinstance(total, int) else None


async def end_app_access(
    http_client: httpx2.AsyncClient, app: tuple[str, str], token: str
) -> httpx2.Response:
    """GitHub's "Delete an app authorization" (docs.github.com/en/rest/apps/oauth-applications, read
    2026-12-24), signed with the app's client ID and secret: every token the app has for this
    user ends, on any computer. 204 is success."""
    return await http_client.request(
        "DELETE",
        f"{REST}/applications/{app[0]}/grant",
        json={"access_token": token},
        auth=app,
        headers={"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": API_VERSION},
        timeout=REQUEST_TIMEOUT,
    )


async def token_refused(http_client: httpx2.AsyncClient, token: str) -> bool:
    """Whether GitHub says a token no longer works: a 401. A 403 can be a limit instead."""
    response = await _request(http_client, token, "GET", "/user")
    return response.status_code == httpx2.codes.UNAUTHORIZED


async def check_github_token(
    api_key: str, *, http_client: httpx2.AsyncClient | None = None
) -> None:
    """Who the token belongs to: read-only, and fails exactly like the real calls would."""
    await github_login(api_key, http_client=http_client)


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BranchParams(_Params):
    owner: str = Field(pattern=r"^[A-Za-z0-9-]+$", description="Repository owner.")
    repo: str = Field(pattern=r"^[A-Za-z0-9_.-]*[A-Za-z0-9_-][A-Za-z0-9_.-]*$")
    branch: str = Field(min_length=1, description="Merged branch to delete (never the default).")
    pull_number: int | None = Field(
        default=None, gt=0, description="Merged PR number, especially after squash or rebase."
    )
    #: Filled in by Enzo before asking: the commit the branch points at.
    expected_sha: str | None = Field(default=None, description="Leave empty; Enzo fills it in.")

    @model_validator(mode="after")
    def require_branch_path(self) -> Self:
        if any(part in ("", ".", "..") for part in self.branch.split("/")):
            msg = "Use a branch name with nonempty path components"
            raise ValueError(msg)
        return self


class Done(BaseModel):
    done: str
    url: str | None = None


class ReleaseParams(_Params):
    owner: str = Field(min_length=1, description="Repository owner.")
    repo: str = Field(min_length=1, description="Repository name.")
    tag: str = Field(min_length=1, description="Tag to create, e.g. v1.2.3.")
    target: str | None = Field(
        default=None, description="Branch or commit (default branch if empty)."
    )
    title: str | None = Field(default=None, description="Release title (the tag if empty).")
    notes: str = Field(default="", description="Release notes (Markdown).")
    draft: bool = Field(default=False, description="Create as a draft.")
    prerelease: bool = Field(default=False, description="Mark as a pre-release.")


class ReviewParams(_Params):
    owner: str = Field(pattern=r"^[A-Za-z0-9-]+$", description="Repository owner.")
    repo: str = Field(pattern=r"^[A-Za-z0-9_.-]*[A-Za-z0-9_-][A-Za-z0-9_.-]*$")
    pull_number: int = Field(gt=0, description="Pull request number.")
    commit_sha: str = Field(
        pattern=r"^[0-9a-f]{40}$", description="Full head commit SHA of the PR you reviewed."
    )
    event: Literal["COMMENT", "APPROVE", "REQUEST_CHANGES"]
    body: str = Field(default="", max_length=10_000, description="Exact review text (Markdown).")

    @model_validator(mode="after")
    def require_review_text(self) -> Self:
        if self.event != "APPROVE" and not self.body.strip():
            msg = "A comment or request for changes needs review text"
            raise ValueError(msg)
        return self

    @property
    def path(self) -> str:
        return f"/repos/{self.owner}/{self.repo}/pulls/{self.pull_number}"


_REVIEW_LABEL = {"COMMENT": "Comment", "APPROVE": "Approve", "REQUEST_CHANGES": "Request changes"}


def rest_tools(token: TokenProvider, http: httpx2.AsyncClient) -> list[Tool[Any, Any]]:
    """GitHub actions implemented as direct REST calls."""

    async def check_review_head(params: ReviewParams) -> None:
        pr = await _json(http, token, "GET", params.path)
        if pr.get("state") != "open":
            msg = "the pull request is not open, so no review was submitted"
            raise ConnectorError(msg)
        head = pr.get("head")
        if not isinstance(head, dict) or head.get("sha") != params.commit_sha:
            msg = "the pull request head could not be verified or has changed; review it again"
            raise ConnectorError(msg)

    async def preview_review(params: ReviewParams) -> Prepared[ReviewParams]:
        await check_review_head(params)
        summary = (
            f"GitHub: {_REVIEW_LABEL[params.event]} in a review on "
            f"{params.owner}/{params.repo}#{params.pull_number}"
        )
        detail = f"Reviewed commit: {params.commit_sha}\n\n{params.body or '(no review text)'}"
        return Prepared(params, detail=detail, summary=summary)

    @tool(
        name="github_submit_pull_request_review",
        description=(
            "GitHub: submit a top-level PR review (comment, approve, or request changes). "
            "Read the PR and its diff first. Use the full head SHA you reviewed and the exact "
            "review text. This posts to GitHub only after approval."
        ),
        requires_approval=True,
        always_asks="it submits a review to GitHub",
        untrusted_output=True,
        prepare=preview_review,
        outbound=lambda params: [Outgoing(params.body, "message")] if params.body else [],
    )
    async def submit_review(params: ReviewParams) -> Done:
        await check_review_head(params)
        payload = {"commit_id": params.commit_sha, "event": params.event, "body": params.body}
        review = await _json(http, token, "POST", f"{params.path}/reviews", payload)
        return Done(done="submitted pull request review", url=review.get("html_url"))

    async def pin_branch(params: BranchParams) -> Prepared[BranchParams]:
        return await _pin_branch(http, token, params)

    @tool(
        name="github_delete_branch",
        description=(
            "GitHub: delete a merged branch. Give its merged pull request number after a squash "
            "or rebase. Needs approval."
        ),
        requires_approval=True,
        always_asks="deletes",
        untrusted_output=True,
        summary=_delete_summary,
        prepare=pin_branch,
    )
    async def delete_branch(params: BranchParams) -> Done:
        if params.expected_sha is None:
            msg = "no approved branch commit was recorded; ask again"
            raise ConnectorError(msg)
        await pin_branch(params)
        if await _branch_head(http, token, params) != params.expected_sha:
            msg = "the branch moved after you approved, so it was not deleted; ask again"
            raise ConnectorError(msg)
        branch = quote(params.branch)
        path = f"/repos/{params.owner}/{params.repo}/git/refs/heads/{branch}"
        await _json(http, token, "DELETE", path)
        return Done(done=f"deleted branch {params.branch}")

    @tool(
        name="github_create_release",
        description="GitHub: create a release and its tag. Publishes it publicly. Needs approval.",
        requires_approval=True,
        always_asks="publishes",
        untrusted_output=True,
        summary=_release_summary,
    )
    async def create_release(params: ReleaseParams) -> Done:
        body: dict[str, Any] = {
            "tag_name": params.tag,
            "name": params.title or params.tag,
            "body": params.notes,
            "draft": params.draft,
            "prerelease": params.prerelease,
        }
        if params.target:
            body["target_commitish"] = params.target
        path = f"/repos/{params.owner}/{params.repo}/releases"
        made = await _json(http, token, "POST", path, body)
        return Done(done=f"created release {params.tag}", url=made.get("html_url"))

    return [delete_branch, create_release, submit_review]


async def _branch_merge_evidence(
    http: httpx2.AsyncClient, token: TokenProvider, params: BranchParams, sha: str, default: str
) -> str:
    where = f"{params.owner}/{params.repo}"
    if params.pull_number is None:
        base = quote(default, safe="")
        comparison = await _json(
            http, token, "GET", f"/repos/{where}/compare/{base}...{sha}?per_page=1"
        )
        if comparison.get("status") in ("behind", "identical"):
            return f"This commit is already in {default}."
        msg = "could not verify that the branch is merged; give its merged pull request number"
        raise ConnectorError(msg)

    pr = await _json(http, token, "GET", f"/repos/{where}/pulls/{params.pull_number}")
    head = pr.get("head")
    head_repo = head.get("repo") if isinstance(head, dict) else None
    if (
        pr.get("merged") is True
        and isinstance(head, dict)
        and head.get("sha") == sha
        and head.get("ref") == params.branch
        and isinstance(head_repo, dict)
        and str(head_repo.get("full_name", "")).casefold() == where.casefold()
    ):
        return f"GitHub reports this commit was merged in pull request #{params.pull_number}."
    msg = "the pull request does not show a merge of this exact branch and commit"
    raise ConnectorError(msg)


async def _pin_branch(
    http: httpx2.AsyncClient, token: TokenProvider, params: BranchParams
) -> Prepared[BranchParams]:
    where = f"{params.owner}/{params.repo}"
    repo = await _json(http, token, "GET", f"/repos/{where}")
    default = repo.get("default_branch")
    if not isinstance(default, str) or not default:
        msg = "could not verify the repository's default branch"
        raise ConnectorError(msg)
    if default == params.branch:
        msg = f"{params.branch} is the default branch of {where}; Enzo never deletes it"
        raise ConnectorError(msg)
    sha = await _branch_head(http, token, params)
    if params.expected_sha and params.expected_sha != sha:
        msg = "the branch moved after you approved, so it was not deleted; ask again"
        raise ConnectorError(msg)
    evidence = await _branch_merge_evidence(http, token, params, sha, default)
    detail = f"Deletes branch {params.branch} of {where}, now at commit {sha[:12]}. {evidence}"
    return Prepared(params.model_copy(update={"expected_sha": sha}), detail)


def _delete_summary(params: BranchParams) -> str:
    return f"GitHub: delete branch {params.branch} ({params.owner}/{params.repo})"


def _release_summary(params: ReleaseParams) -> str:
    return f"GitHub: publish release {params.tag} ({params.owner}/{params.repo})"


async def _branch_head(http: httpx2.AsyncClient, token: TokenProvider, params: BranchParams) -> str:
    branch = quote(params.branch)
    path = f"/repos/{params.owner}/{params.repo}/git/ref/heads/{branch}"
    ref = await _json(http, token, "GET", path)
    sha: str = ref["object"]["sha"]
    return sha


async def _request(
    http: httpx2.AsyncClient | None,
    token: str,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
) -> httpx2.Response:
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": API_VERSION,
    }
    if http is None:
        async with httpx2.AsyncClient(timeout=20) as own:
            return await own.request(method, REST + path, headers=headers, json=body)
    return await http.request(method, REST + path, headers=headers, json=body)


async def _json(
    http: httpx2.AsyncClient,
    token: TokenProvider,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
) -> dict[str, Any]:
    try:
        key = await _resolve(token)
    except AuthError as exc:
        raise ConnectorError(str(exc), stop="auth") from exc
    except RateLimitError as exc:
        raise ConnectorError(str(exc), stop="rate_limited") from exc
    except BrainError as exc:
        msg = f"could not reach GitHub to renew the sign-in ({exc.kind}); nothing was done"
        raise ConnectorError(msg) from exc
    if not key:
        msg = "GitHub is not connected: run /login github"
        raise ConnectorError(msg, stop="auth")
    try:
        response = await _request(http, key, method, path, body)
    except httpx2.HTTPError as exc:
        lost = method != "GET" and not never_sent(exc)
        msg = unreachable("GitHub", exc, lost=lost) or "could not reach GitHub"
        raise ConnectorError(msg) from exc
    if response.status_code == 204:
        return {}
    if "not accessible by integration" in response.text.lower() or (
        response.status_code == httpx2.codes.NOT_FOUND and key.startswith(_FROM_APP)
    ):
        msg = (
            f"GitHub refused {method} {path}: it is not there, or Enzo was not given this "
            f"repository. The user chooses Enzo's repositories at {INSTALLATIONS_URL}; in an "
            "organization, an owner may have to approve it"
        )
        raise ConnectorError(msg)
    if response.status_code in (401, 403) and response.headers.get("x-ratelimit-remaining") != "0":
        msg = "GitHub rejected the token: reconnect with /login github"
        raise ConnectorError(msg)
    if response.status_code in (403, 429):
        msg = "GitHub is rate limiting Enzo: stopped, nothing was retried"
        raise ConnectorError(msg)
    if response.status_code >= 400:
        msg = f"GitHub answered HTTP {response.status_code} for {method} {path}"
        if method != "GET" and response.status_code >= httpx2.codes.INTERNAL_SERVER_ERROR:
            msg = may_be_done("GitHub", msg)
        raise ConnectorError(msg)
    data = response.json()
    return data if isinstance(data, dict) else {"items": data}
