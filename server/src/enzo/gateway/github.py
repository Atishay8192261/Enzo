"""Sign in with GitHub endpoints: one click (ADR 0127), or a typed code (ADR 0073).

``POST /connections/github/sign-in`` starts one. An app whose browser can come back to this
gateway asks for ``browser``, and gets ``url``: a short local link that forwards to GitHub, so the
full address never passes through an app or its output. Where that can't work here (no client
secret, a port GitHub does not know), or the app didn't ask, the answer holds a code to type and
GitHub's page for it. Either way the app then polls ``POST /connections/github/sign-in/{id}``.

GitHub sends the browser back to ``/auth/github/callback``. With no repository chosen yet, the tab
goes on to GitHub's page for that, which ends in ``/auth/github/installed``. The browser routes
carry no bearer token (a browser can't send one): each attempt's random id and single-use state
protect them, and access logs drop their query string.
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, params
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict

from enzo.accounts.github import (
    CALLBACK_PATH,
    INSTALLED_PATH,
    PERMISSIONS_URL,
    Attempt,
    GitHubSignIn,
    SignInError,
    ThrottledError,
)
from enzo.gateway.chatgpt import _NO_STORE, LOOPBACK, _page
from enzo.gateway.connections import AccountsDep

_LINK = (PERMISSIONS_URL, "See what Enzo may do in your GitHub account")


class StartIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: The user's browser runs on this computer, so GitHub can send it back here.
    browser: bool = False


class StartOut(BaseModel):
    login_id: str
    #: One click: open this in the browser. None: show the code instead.
    url: str | None = None
    #: The typed code, and where to type it. Empty with ``url``.
    verification_url: str
    user_code: str
    interval: int
    expires_in: int


class AttemptOut(BaseModel):
    #: Still "pending" while the browser is on GitHub's page for choosing repositories: the
    #: message then says that the user is signed in, and what is left.
    status: Literal["pending", "connected", "failed"]
    message: str | None
    #: Signed in with Enzo's GitHub App, but no repository chosen yet: where to choose them.
    install_url: str | None = None


def _out(attempt: Attempt) -> AttemptOut:
    return AttemptOut(
        status="pending" if attempt.choosing_until is not None else attempt.status,
        message=attempt.message,
        install_url=attempt.install_url,
    )


def sign_in_of(accounts: AccountsDep) -> GitHubSignIn:
    if accounts.github is None:
        if accounts.vault is None:
            raise HTTPException(503, "GitHub sign-in needs the credential vault, which is off")
        raise HTTPException(
            503,
            "GitHub OAuth sign-in is not configured (set ENZO_GITHUB_CLIENT_ID), "
            "or connect a personal access token",
        )
    return accounts.github


SignInDep = Annotated[GitHubSignIn, Depends(sign_in_of)]


def github_routes(auth: params.Depends, port: int) -> APIRouter:
    router = APIRouter()
    base = f"http://{LOOPBACK}:{port}"

    @router.post("/connections/github/sign-in", dependencies=[auth])
    async def start(sign_in: SignInDep, body: StartIn | None = None) -> StartOut:
        in_browser = body is not None and body.browser and sign_in.one_click
        try:
            attempt = (
                sign_in.start_browser() if in_browser else await sign_in.start(background=True)
            )
        except ThrottledError as exc:
            raise HTTPException(429, str(exc)) from exc
        except SignInError as exc:
            raise HTTPException(502, str(exc)) from exc
        return StartOut(
            login_id=attempt.id,
            url=f"{base}/auth/github/{attempt.id}" if in_browser else None,
            verification_url=attempt.verification_url,
            user_code=attempt.user_code,
            interval=attempt.interval,
            expires_in=attempt.expires_in,
        )

    @router.post("/connections/github/sign-in/{login_id}", dependencies=[auth])
    async def poll(login_id: str, sign_in: SignInDep) -> AttemptOut:
        attempt = await sign_in.poll(login_id)
        if attempt is None:
            raise HTTPException(404, "this sign-in expired: start again with /login github")
        return _out(attempt)

    @router.delete("/connections/github/sign-in/{login_id}", dependencies=[auth])
    async def cancel(login_id: str, sign_in: SignInDep) -> AttemptOut:
        attempt = sign_in.cancel(login_id)
        if attempt is None:
            raise HTTPException(404, "this sign-in expired: start again with /login github")
        return _out(attempt)

    # Both before the {login_id} route, which would otherwise take their names as an id.
    @router.get(CALLBACK_PATH, include_in_schema=False, response_model=None)
    async def callback(request: Request, sign_in: SignInDep) -> RedirectResponse | HTMLResponse:
        attempt = await sign_in.finish(dict(request.query_params))
        if attempt is None:
            return _page("This sign-in is unknown or expired", "Start again from Enzo.", 400, _LINK)
        if attempt.status != "connected":
            return _page(
                "GitHub sign-in did not finish", attempt.message or "Try again.", 400, _LINK
            )
        if attempt.install_url is None:
            return _signed_in(attempt)
        if sign_in.comes_back_from_choosing:
            return RedirectResponse(attempt.install_url, status_code=302, headers=_NO_STORE)
        return _page(
            "Signed in to Enzo",
            "One step left: choose the repositories Enzo may use. GitHub's last page may not open "
            "after that. Close it and go back to Enzo.",
            link=(attempt.install_url, "Choose repositories"),
        )

    @router.get(INSTALLED_PATH, include_in_schema=False)
    async def installed(sign_in: SignInDep) -> HTMLResponse:
        attempt = await sign_in.came_back()
        if attempt is None:
            return _page("You can go back to Enzo", "You can close this tab.", link=_LINK)
        if attempt.install_url is None:
            return _signed_in(attempt)
        return _page(
            "GitHub hasn't given Enzo a repository yet",
            "In an organization, an owner may have to approve it first. You can close this tab and "
            "go back to Enzo.",
            link=(attempt.install_url, "Choose repositories"),
        )

    @router.get("/auth/github/{login_id}", include_in_schema=False, response_model=None)
    def go(login_id: str, sign_in: SignInDep) -> RedirectResponse | HTMLResponse:
        url = sign_in.authorize_url(login_id)
        if url is None:
            return _page(
                "This sign-in link expired", "Start again from Enzo: /login github.", link=_LINK
            )
        return RedirectResponse(url, status_code=302, headers=_NO_STORE)

    return router


def _signed_in(attempt: Attempt) -> HTMLResponse:
    return _page(
        "Signed in to Enzo",
        f"{attempt.message} You can close this tab and go back to Enzo.",
        link=_LINK,
    )
