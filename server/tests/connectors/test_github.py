"""GitHub's own pieces: the REST tools, the token check, and tools following the account."""

import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx2
import pytest
from pydantic import BaseModel

from enzo.accounts.service import AccountsService
from enzo.brain import AuthError, Message, ProviderServerError, RateLimitError, ToolCall
from enzo.brain.config import load_config
from enzo.brain.fake import ScriptedBrain
from enzo.brain.toolcall import ValidatedCall
from enzo.connectors.github import API_VERSION, check_github_token, github_tools, rest_tools
from enzo.connectors.mcp import ConnectorError
from enzo.gateway.app import Connectors
from enzo.gateway.connections import SERVICES
from enzo.tools import ToolRegistry
from tests.accounts.vaults import file_store
from tests.agent.test_loop import run
from tests.connectors.fake_github import client_for, fake_github
from tests.fakes import fake_key

TOKEN = fake_key("github")
REVIEW_SHA = "1" * 40
REVIEW_URL = "https://github.com/octo/site/pull/7#pullrequestreview-42"
type Handler = Callable[[httpx2.Request], httpx2.Response]


class FakeRest:
    """api.github.com for one repo: a feature branch, a pull request and releases."""

    def __init__(self) -> None:
        self.feature_sha = "1111111111111111"
        self.default_branch = "main"
        self.feature_branch = "feature"
        self.comparison = "behind"
        self.merged_head = self.feature_sha
        self.review_sha = REVIEW_SHA
        self.requests: list[httpx2.Request] = []
        self.status: int | None = None

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if self.status is not None:
            return httpx2.Response(self.status, json={"message": "nope"})
        path, method = request.url.path, request.method
        if path == "/repos/octo/site" and method == "GET":
            return httpx2.Response(200, json={"default_branch": self.default_branch})
        if path.endswith(f"/git/ref/heads/{self.feature_branch}") and method == "GET":
            return httpx2.Response(200, json={"object": {"sha": self.feature_sha}})
        if path.endswith(f"/git/refs/heads/{self.feature_branch}") and method == "DELETE":
            return httpx2.Response(204)
        if path.endswith("/releases") and method == "POST":
            return httpx2.Response(
                201, json={"html_url": "https://github.com/octo/site/releases/v1"}
            )
        return self.pr_response(path, method)

    def pr_response(self, path: str, method: str) -> httpx2.Response:
        if path.startswith("/repos/octo/site/compare/") and method == "GET":
            return httpx2.Response(200, json={"status": self.comparison})
        if path == "/repos/octo/site/pulls/5" and method == "GET":
            return httpx2.Response(
                200,
                json={
                    "merged": True,
                    "head": {
                        "sha": self.merged_head,
                        "ref": "feature",
                        "repo": {"full_name": "octo/site"},
                    },
                },
            )
        if path == "/repos/octo/site/pulls/7" and method == "GET":
            return httpx2.Response(200, json={"state": "open", "head": {"sha": self.review_sha}})
        if path == "/repos/octo/site/pulls/7/reviews" and method == "POST":
            return httpx2.Response(200, json={"html_url": REVIEW_URL})
        return httpx2.Response(404, json={"message": "Not Found"})


def call(name: str, **args: Any) -> ToolCall:
    return ToolCall(id="c1", name=name, arguments_json=json.dumps(args))


def args_of(registry: ToolRegistry, c: ToolCall) -> BaseModel:
    checked = registry.validate(c)
    assert isinstance(checked, ValidatedCall)
    return checked.args


async def rest(fake: FakeRest) -> tuple[ToolRegistry, httpx2.AsyncClient]:
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(fake))
    return ToolRegistry(rest_tools(lambda: TOKEN, http)), http


async def test_deleting_a_branch_is_pinned_and_rechecked() -> None:
    fake = FakeRest()
    registry, http = await rest(fake)
    async with http:
        t = registry.get("github_delete_branch")
        assert t is not None
        assert t.requires_approval
        assert t.prepare is not None
        args = args_of(
            registry, call("github_delete_branch", owner="octo", repo="site", branch="feature")
        )
        prepared = await t.prepare(args)
        assert prepared.args.model_dump()["expected_sha"] == fake.feature_sha
        assert prepared.detail == (
            "Deletes branch feature of octo/site, now at commit 111111111111. "
            "This commit is already in main."
        )
        pinned = call("github_delete_branch", **prepared.args.model_dump())
        assert (await registry.execute(pinned)).status == "ok"
        assert fake.requests[-1].method == "DELETE"
        headers = fake.requests[-1].headers
        assert (headers["authorization"], headers["x-github-api-version"]) == (
            f"Bearer {TOKEN}",
            API_VERSION,
        )
        fake.feature_sha = "2222222222222222"  # pushed to after approval
        moved = await registry.execute(pinned)
        assert moved.status == "failed"
        assert "moved after you approved" in moved.result.content


async def test_branch_cleanup_refuses_unmerged_work_before_approval() -> None:
    fake = FakeRest()
    fake.comparison = "ahead"
    registry, http = await rest(fake)
    async with http:
        tool = registry.get("github_delete_branch")
        assert tool is not None
        assert tool.prepare is not None
        request = call("github_delete_branch", owner="octo", repo="site", branch="feature")
        with pytest.raises(ConnectorError, match="could not verify that the branch is merged"):
            await tool.prepare(args_of(registry, request))
    assert all(r.method != "DELETE" for r in fake.requests)


async def test_a_squash_merged_pr_must_match_the_branch_head() -> None:
    fake = FakeRest()
    fake.comparison = "diverged"
    registry, http = await rest(fake)
    async with http:
        tool = registry.get("github_delete_branch")
        assert tool is not None
        assert tool.prepare is not None
        request = call(
            "github_delete_branch", owner="octo", repo="site", branch="feature", pull_number=5
        )
        args = args_of(registry, request)
        fake.merged_head = "previous-head"
        with pytest.raises(ConnectorError, match="exact branch and commit"):
            await tool.prepare(args)
        assert all(r.method != "DELETE" for r in fake.requests)
        fake.merged_head = fake.feature_sha
        prepared = await tool.prepare(args)
        assert prepared.detail
        assert "pull request #5" in prepared.detail
        assert (
            await registry.execute(call(request.name, **prepared.args.model_dump()))
        ).status == "ok"


async def test_branch_cleanup_rechecks_the_default_branch_after_approval() -> None:
    fake = FakeRest()
    registry, http = await rest(fake)
    async with http:
        tool = registry.get("github_delete_branch")
        assert tool is not None
        assert tool.prepare is not None
        request = call("github_delete_branch", owner="octo", repo="site", branch="feature")
        prepared = await tool.prepare(args_of(registry, request))
        fake.default_branch = "feature"
        result = await registry.execute(call(request.name, **prepared.args.model_dump()))
        assert result.status == "failed"
        assert "default branch" in result.result.content
    assert all(r.method != "DELETE" for r in fake.requests)


async def test_branch_cleanup_addresses_the_exact_branch_name() -> None:
    fake = FakeRest()
    fake.feature_branch = "fix/issue#42"
    registry, http = await rest(fake)
    async with http:
        tool = registry.get("github_delete_branch")
        assert tool is not None
        assert tool.prepare is not None
        request = call(
            "github_delete_branch", owner="octo", repo="site", branch=fake.feature_branch
        )
        prepared = await tool.prepare(args_of(registry, request))
        result = await registry.execute(call(request.name, **prepared.args.model_dump()))
        assert result.status == "ok"
    (deleted,) = [r for r in fake.requests if r.method == "DELETE"]
    assert deleted.url.path == "/repos/octo/site/git/refs/heads/fix/issue#42"
    assert deleted.url.fragment == ""


async def test_the_default_branch_is_never_deleted() -> None:
    fake = FakeRest()
    registry, http = await rest(fake)
    async with http:
        t = registry.get("github_delete_branch")
        assert t is not None
        assert t.prepare is not None
        args = args_of(
            registry, call("github_delete_branch", owner="octo", repo="site", branch="main")
        )
        with pytest.raises(Exception, match="default branch of octo/site; Enzo never deletes it"):
            await t.prepare(args)
    assert not [r for r in fake.requests if r.method == "DELETE"]


async def test_a_release_is_published_with_approval() -> None:
    fake = FakeRest()
    registry, http = await rest(fake)
    async with http:
        t = registry.get("github_create_release")
        assert t is not None
        assert t.requires_approval
        args = args_of(registry, call("github_create_release", owner="octo", repo="site", tag="v1"))
        assert t.summary is not None
        assert t.summary(args) == "GitHub: publish release v1 (octo/site)"
        out = await registry.execute(
            call("github_create_release", owner="octo", repo="site", tag="v1")
        )
    assert out.status == "ok"
    body = json.loads(fake.requests[-1].content)
    assert (body["tag_name"], body["name"], body["draft"]) == ("v1", "v1", False)


def review_call(**updates: Any) -> ToolCall:
    args: dict[str, Any] = {
        "owner": "octo",
        "repo": "site",
        "pull_number": 7,
        "commit_sha": REVIEW_SHA,
        "event": "COMMENT",
        "body": "Thanks!\n\nPlease cover the empty state.",
    }
    return call("github_submit_pull_request_review", **(args | updates))


@pytest.mark.parametrize("decision", [True, False])
@pytest.mark.parametrize("event", ["COMMENT", "APPROVE", "REQUEST_CHANGES"])
async def test_pr_review_waits_for_exact_approval(decision: bool, event: str) -> None:
    fake = FakeRest()
    registry, http = await rest(fake)
    review = review_call(event=event)
    expected = json.loads(review.arguments_json)
    brain = ScriptedBrain([Message.assistant(tool_calls=(review,)), Message.assistant("Finished")])
    async with http:
        _, paused = await run(brain, registry)
        assert paused.stop == "approval_pending"
        (request,) = paused.pending
        assert request.arguments == expected
        assert "octo/site#7" in (request.summary or "")
        assert request.detail == f"Reviewed commit: {REVIEW_SHA}\n\n{expected['body']}"
        assert request.session is None
        assert [r.method for r in fake.requests] == ["GET"]

        _, done = await run(
            brain, registry, list(paused.messages), decisions={request.id: decision}
        )
        posts = [r for r in fake.requests if r.method == "POST"]
        (outcome,) = done.tool_outcomes
        if decision:
            (posted,) = posts
            assert posted.url.path == "/repos/octo/site/pulls/7/reviews"
            assert json.loads(posted.content) == {
                "commit_id": REVIEW_SHA,
                "event": event,
                "body": expected["body"],
            }
            assert outcome.status == "ok"
            assert REVIEW_URL in outcome.result.content
        else:
            assert posts == []
            assert outcome.status == "declined"


async def test_pr_review_never_posts_to_a_changed_head() -> None:
    fake = FakeRest()
    registry, http = await rest(fake)
    review = review_call()
    brain = ScriptedBrain(
        [Message.assistant(tool_calls=(review,)), Message.assistant("Review not submitted")]
    )
    async with http:
        _, paused = await run(brain, registry)
        (request,) = paused.pending
        fake.review_sha = "2" * 40
        _, stopped = await run(brain, registry, list(paused.messages), decisions={request.id: True})
        (outcome,) = stopped.tool_outcomes
        assert outcome.status == "failed"
        assert "review it again" in outcome.result.content
        # The handler also refuses a stale target if it changes after preparation.
        assert (await registry.execute(review)).status == "failed"
    assert all(r.method == "GET" for r in fake.requests)


@pytest.mark.parametrize("bad", [{"event": "PENDING"}, {"body": " "}, {"repo": ".."}])
async def test_invalid_review_never_reaches_github(bad: dict[str, str]) -> None:
    fake = FakeRest()
    registry, http = await rest(fake)
    async with http:
        assert not isinstance(registry.validate(review_call(**bad)), ValidatedCall)
    assert fake.requests == []


@pytest.mark.parametrize(
    ("status", "message"),
    [(401, "rejected the token: reconnect with /login github"), (429, "rate limiting")],
)
async def test_rest_failures_say_what_to_do(status: int, message: str) -> None:
    fake = FakeRest()
    fake.status = status
    registry, http = await rest(fake)
    async with http:
        out = await registry.execute(call("github_create_release", owner="o", repo="r", tag="v1"))
    assert out.status == "failed"
    assert message in out.result.content


@pytest.mark.parametrize(
    ("status", "headers", "error"),
    [
        (200, {}, None),
        (401, {}, AuthError),
        (403, {"x-ratelimit-remaining": "0"}, RateLimitError),
        (429, {}, RateLimitError),
        (500, {}, ProviderServerError),
    ],
)
async def test_token_check(
    status: int, headers: dict[str, str], error: type[Exception] | None
) -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(status, json={"login": "octo"}, headers=headers)

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as http:
        if error is None:
            await check_github_token(TOKEN, http_client=http)
        else:
            with pytest.raises(error):
                await check_github_token(TOKEN, http_client=http)
    assert str(seen[0].url) == "https://api.github.com/user"


async def test_github_tools_follow_the_account(tmp_path: Path) -> None:
    server, _ = fake_github()
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(FakeRest())) as http:
        assert await github_tools(lambda: None, http) == []  # not connected: no tools
        tools = await github_tools(lambda: TOKEN, http, connect=lambda: client_for(server))
    names = {t.name for t in tools}
    assert {
        "github_merge_pull_request",
        "github_delete_branch",
        "github_create_release",
        "github_submit_pull_request_review",
    } <= names


async def test_connectors_swap_tools_when_the_account_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server, _ = fake_github()

    async def check(_key: str) -> None:
        return None

    services = {"github": replace(SERVICES["github"], check=check)}
    accounts = AccountsService(load_config(), file_store(tmp_path), check_key, services=services)
    registry = ToolRegistry()

    async def tools_with_fake(
        token: Callable[[], str | None], http: httpx2.AsyncClient, **more: Any
    ) -> list[Any]:
        return await github_tools(token, http, connect=lambda: client_for(server), **more)

    monkeypatch.setattr("enzo.gateway.app.github_tools", tools_with_fake)
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(FakeRest())) as http:
        hub = Connectors(registry, accounts, http)
        await hub.refresh("github")
        assert not [s for s in registry.specs() if s.name.startswith("github_")]
        await accounts.connect_api_key("github", TOKEN)
        await hub.refresh("github")
        assert registry.get("github_merge_pull_request") is not None
        accounts.disconnect("github")
        await hub.refresh("github")
        assert registry.get("github_merge_pull_request") is None
        await hub.close()


async def check_key(_cfg: Any, _key: str) -> None:
    return None


INSTALL = "https://github.com/apps/enzo-agent/installations/new"


async def test_enzos_app_cannot_create_repositories_so_it_does_not_offer_to() -> None:
    """It would need the right to administer every repository (ADR 0113). A token still may."""
    server, _ = fake_github()

    async def names(install_url: str | None) -> set[str]:
        tools = await github_tools(
            lambda: TOKEN,
            httpx2.AsyncClient(),
            connect=lambda: client_for(server),
            install_url=install_url,
        )
        return {t.name for t in tools}

    assert await names(None) - await names(INSTALL) == {"github_create_repository"}


@pytest.mark.parametrize(
    ("refusal", "says"),
    [
        ("403 Resource not accessible by integration []", "Enzo may not do this in octo/site"),
        ("404 Not Found []", "Enzo was not given octo/site"),
    ],
)
async def test_a_repository_enzo_was_not_given_says_where_to_add_it(
    refusal: str, says: str
) -> None:
    server, state = fake_github()
    state.forbidden = {"list_branches"}
    state.refusal = refusal
    tools = await github_tools(
        lambda: TOKEN,
        httpx2.AsyncClient(),
        connect=lambda: client_for(server),
        install_url=INSTALL,
    )
    branches = next(t for t in tools if t.name == "github_list_branches")
    with pytest.raises(ConnectorError) as refused:
        await branches.handler(branches.params.model_validate({"owner": "octo", "repo": "site"}))
    text = str(refused.value)
    assert says in text
    assert INSTALL in text
    assert "an owner may have to approve" in text


@pytest.mark.parametrize(
    ("token", "status", "body", "says"),
    [
        ("ghu_app", 404, "Not Found", "Enzo was not given this repository"),
        ("ghu_app", 403, "Resource not accessible by integration", "was not given this repository"),
        (TOKEN, 404, "Not Found", "GitHub answered HTTP 404"),
        (TOKEN, 403, "nope", "GitHub rejected the token"),
        (TOKEN, 307, "Moved", "has moved, so nothing was done"),  # not "created release v1"
    ],
)
async def test_rest_refusals_of_the_app_are_not_called_a_bad_token(
    token: str, status: int, body: str, says: str
) -> None:
    http = httpx2.AsyncClient(
        transport=httpx2.MockTransport(lambda _: httpx2.Response(status, json={"message": body}))
    )
    release = next(t for t in rest_tools(lambda: token, http) if "release" in t.name)
    with pytest.raises(ConnectorError, match=says):
        await release.handler(
            release.params.model_validate({"owner": "octo", "repo": "site", "tag": "v1"})
        )
