"""The login vault from the apps (ADR 0093): set up, unlock, lock, add, delete and list.

Done by the user in an app, never by the brain. No answer holds a password or the passphrase."""

from collections.abc import Callable

from fastapi import APIRouter, HTTPException, Request, params
from pydantic import BaseModel, ConfigDict, Field

from enzo.logins import MIN_PASSPHRASE, Login, LoginsError, LoginVault, Method


class LoginOut(BaseModel):
    id: str
    site: str
    username: str
    method: Method


class LoginsOut(BaseModel):
    set_up: bool
    unlocked: bool
    logins: list[LoginOut]


class PassphraseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    passphrase: str = Field(min_length=1, max_length=500)


class LoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    site: str = Field(min_length=1, max_length=300)
    username: str = Field(min_length=1, max_length=300)
    #: Needed for "password", and refused for any other method: they keep no password.
    password: str = Field(default="", max_length=1000)
    method: Method = "password"


def _vault(request: Request) -> LoginVault:
    vault: LoginVault | None = getattr(request.app.state, "logins", None)
    if vault is None:
        raise HTTPException(404, "Logins are not set up here")
    return vault


def _out(vault: LoginVault) -> LoginsOut:
    try:
        logins = vault.logins()
    except LoginsError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    return LoginsOut(
        set_up=vault.set_up,
        unlocked=vault.unlocked,
        logins=[_one(x) for x in logins],
    )


def _one(login: Login) -> LoginOut:
    return LoginOut(id=login.id, site=login.site, username=login.username, method=login.method)


def login_routes(auth: params.Depends) -> APIRouter:
    router = APIRouter(prefix="/logins", dependencies=[auth])

    @router.get("")
    def show(request: Request) -> LoginsOut:
        return _out(_vault(request))

    @router.post("/setup")
    def setup(body: PassphraseIn, request: Request) -> LoginsOut:
        vault = _vault(request)
        if len(body.passphrase) < MIN_PASSPHRASE:
            raise HTTPException(422, f"The passphrase needs at least {MIN_PASSPHRASE} characters")
        _do(vault.setup, body.passphrase)
        return _out(vault)

    @router.post("/unlock")
    def unlock(body: PassphraseIn, request: Request) -> LoginsOut:
        vault = _vault(request)
        _do(vault.unlock, body.passphrase)
        return _out(vault)

    @router.post("/lock")
    def lock(request: Request) -> LoginsOut:
        vault = _vault(request)
        vault.lock()
        return _out(vault)

    @router.post("", status_code=201)
    def add(body: LoginIn, request: Request) -> LoginOut:
        vault = _vault(request)
        return _one(_do(vault.add, body.site, body.username, body.password, body.method))

    @router.delete("/{login_id}")
    def delete(login_id: str, request: Request) -> LoginsOut:
        vault = _vault(request)
        if not _do(vault.delete, login_id):
            raise HTTPException(404, "There is no such saved login")
        return _out(vault)

    return router


def _do[**P, R](step: Callable[P, R], *args: P.args, **kw: P.kwargs) -> R:
    try:
        return step(*args, **kw)
    except LoginsError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
