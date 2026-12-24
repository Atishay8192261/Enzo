"""Sign in with Tavily endpoints (ADR 0114), the same shape as Sign in with Google.

The app starts a sign-in and gets a short local link that forwards the browser to Tavily; Tavily
sends the browser back to ``/auth/tavily/callback`` here, and the app polls the attempt. The two
browser routes carry no bearer token (a browser can't send one): each attempt's random id and
single-use state protect them, and access logs drop their query string.
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, params
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel

from enzo.connectors.custom import CustomError
from enzo.connectors.tavily import CALLBACK_PATH, TavilySignIn
from enzo.gateway.chatgpt import _NO_STORE, LOOPBACK, _page
from enzo.gateway.connections import AccountsDep

_LINK = ("https://app.tavily.com", "Your Tavily account")


class StartOut(BaseModel):
    login_id: str
    #: Open this in the browser: a local address on the gateway that forwards to Tavily.
    url: str


class AttemptOut(BaseModel):
    status: Literal["pending", "connected", "failed"]
    message: str | None


def sign_in_of(accounts: AccountsDep) -> TavilySignIn:
    if accounts.tavily is None:
        raise HTTPException(503, "Sign in with Tavily needs the credential vault, which is off")
    return accounts.tavily


SignInDep = Annotated[TavilySignIn, Depends(sign_in_of)]


def tavily_routes(auth: params.Depends, port: int) -> APIRouter:
    router = APIRouter()
    base = f"http://{LOOPBACK}:{port}"

    @router.post("/connections/tavily/sign-in", dependencies=[auth])
    async def start(sign_in: SignInDep) -> StartOut:
        try:
            attempt = await sign_in.start()
        except CustomError as exc:
            raise HTTPException(502, str(exc)) from exc
        return StartOut(login_id=attempt.id, url=f"{base}/auth/tavily/{attempt.id}")

    @router.get("/connections/tavily/sign-in/{login_id}", dependencies=[auth])
    async def status(login_id: str, sign_in: SignInDep) -> AttemptOut:
        attempt = sign_in.attempt(login_id)
        if attempt is None:
            raise HTTPException(404, "this sign-in expired: start again with /login tavily")
        return AttemptOut(status=attempt.status, message=attempt.message)

    @router.delete("/connections/tavily/sign-in/{login_id}", dependencies=[auth])
    async def cancel(login_id: str, sign_in: SignInDep) -> AttemptOut:
        attempt = await sign_in.cancel(login_id)
        if attempt is None:
            raise HTTPException(404, "this sign-in expired: start again with /login tavily")
        return AttemptOut(status=attempt.status, message=attempt.message)

    # Before the {login_id} route, which would otherwise take "callback" as an id.
    @router.get(CALLBACK_PATH, include_in_schema=False)
    async def callback(request: Request, sign_in: SignInDep) -> HTMLResponse:
        attempt = await sign_in.finish(dict(request.query_params))
        if attempt is None:
            return _page("This sign-in is unknown or expired", "Start again from Enzo.", 400, _LINK)
        if attempt.status == "connected":
            return _page(
                "Signed in to Enzo",
                f"{attempt.message} You can close this tab and go back to Enzo.",
                link=_LINK,
            )
        if attempt.status == "pending":
            return _page(
                "Still finishing",
                "Tavily is slow to answer. You can close this tab: Enzo goes on by itself.",
                link=_LINK,
            )
        return _page("Tavily sign-in did not finish", attempt.message or "Try again.", 400, _LINK)

    @router.get("/auth/tavily/{login_id}", include_in_schema=False, response_model=None)
    async def go(login_id: str, sign_in: SignInDep) -> RedirectResponse | HTMLResponse:
        attempt = sign_in.attempt(login_id)
        if attempt is None or attempt.status != "pending" or attempt.url is None:
            return _page(
                "This sign-in link expired", "Start again from Enzo: /login tavily.", link=_LINK
            )
        return RedirectResponse(attempt.url, status_code=302, headers=_NO_STORE)

    return router
