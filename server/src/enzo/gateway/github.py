"""Sign in with GitHub device-flow endpoints (ADR 0073).

Protected ``POST /connections/github/sign-in`` starts a device authorization request with GitHub
and returns the verification URL, user code, poll interval, and expiry in seconds. Protected
``POST /connections/github/sign-in/{login_id}`` polls GitHub safely, honoring interval/slow_down,
monotonic expiry, and local sign-out cancellation.
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, params
from pydantic import BaseModel

from enzo.accounts.github import Attempt, GitHubSignIn, SignInError, ThrottledError
from enzo.gateway.connections import AccountsDep


class StartOut(BaseModel):
    login_id: str
    verification_url: str
    user_code: str
    interval: int
    expires_in: int


class AttemptOut(BaseModel):
    status: Literal["pending", "connected", "failed"]
    message: str | None
    #: Signed in with Enzo's GitHub App, but no repository chosen yet: where to choose them.
    install_url: str | None = None


def _out(attempt: Attempt) -> AttemptOut:
    return AttemptOut(
        status=attempt.status, message=attempt.message, install_url=attempt.install_url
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


def github_routes(auth: params.Depends) -> APIRouter:
    router = APIRouter(dependencies=[auth])

    @router.post("/connections/github/sign-in")
    async def start(sign_in: SignInDep) -> StartOut:
        try:
            attempt = await sign_in.start(background=True)
        except ThrottledError as exc:
            raise HTTPException(429, str(exc)) from exc
        except SignInError as exc:
            raise HTTPException(502, str(exc)) from exc
        return StartOut(
            login_id=attempt.id,
            verification_url=attempt.verification_url,
            user_code=attempt.user_code,
            interval=attempt.interval,
            expires_in=attempt.expires_in,
        )

    @router.post("/connections/github/sign-in/{login_id}")
    async def poll(login_id: str, sign_in: SignInDep) -> AttemptOut:
        attempt = await sign_in.poll(login_id)
        if attempt is None:
            raise HTTPException(404, "this sign-in expired: start again with /login github")
        return _out(attempt)

    @router.delete("/connections/github/sign-in/{login_id}")
    async def cancel(login_id: str, sign_in: SignInDep) -> AttemptOut:
        attempt = sign_in.cancel(login_id)
        if attempt is None:
            raise HTTPException(404, "this sign-in expired: start again with /login github")
        return _out(attempt)

    return router
