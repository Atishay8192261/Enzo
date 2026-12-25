"""Why Enzo cannot use the Postgres named by ``ENZO_DATABASE_URL``, in plain words.

A wrong URL used to end every command in a driver's traceback, and ``enzo doctor`` said the
database was fine without connecting. The bundled database is not covered: Enzo starts it
itself, so a failure there is Enzo's own and keeps its traceback.
"""

import contextlib
import os
import socket
from collections.abc import Iterator
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sqlalchemy.engine import URL

#: Where a user's own Postgres is named. Unset: Enzo runs its bundled one.
OWN = "ENZO_DATABASE_URL"
#: How long ``enzo doctor`` waits for the server before saying nothing answers.
TIMEOUT = 5.0
PGVECTOR = "https://github.com/pgvector/pgvector#installation"
#: The extension Enzo's migrations create (migration 0013, for search by meaning).
EXTENSION = "vector"


class NewerDatabaseError(Exception):
    """A newer Enzo changed the database: this one says so in words and changes nothing."""


class DatabaseUnreachableError(Exception):
    """The user's own Postgres cannot be used; the message says why and how to fix it."""


def _causes(exc: BaseException) -> Iterator[BaseException]:
    seen: set[int] = set()
    todo: list[BaseException] = [exc]
    while todo:
        e = todo.pop()
        if id(e) in seen:
            continue
        seen.add(id(e))
        yield e
        todo += [c for c in (e.__cause__, e.__context__) if c is not None]


def _place(url: "URL") -> str:
    return f"{url.host}:{url.port or 5432}" if url.host else "the local Postgres socket"


def _unanswered(e: BaseException) -> bool:
    if isinstance(e, ConnectionError | socket.gaierror | TimeoutError):
        return True
    # A name with more than one address (localhost: ::1 and 127.0.0.1) fails as one plain
    # OSError that lists each refusal.
    return type(e) is OSError and str(e).startswith("Multiple exceptions:")


def _words(e: BaseException, u: "URL") -> str | None:
    import asyncpg  # noqa: PLC0415 - the CLI imports this module: keep its start light

    place = _place(u)
    if isinstance(e, asyncpg.InvalidCatalogNameError):
        return (
            f'The database "{u.database}" does not exist at {place}. Create it '
            f"(createdb {u.database}) or fix {OWN}."
        )
    if isinstance(e, asyncpg.InvalidPasswordError | asyncpg.InvalidAuthorizationSpecificationError):
        return (
            f'Postgres at {place} refused the user "{u.username}". Check the user name and '
            f"password in {OWN}."
        )
    if isinstance(e, asyncpg.PostgresError) and 'extension "vector"' in str(e):
        return _no_vector(u)
    if _unanswered(e):
        return f"Nothing answers at {place}. Is Postgres running there? Check {OWN}."
    return None


def _no_vector(u: "URL") -> str:
    return (
        f"pgvector is not installed in the Postgres at {_place(u)}. Install it ({PGVECTOR}), or "
        f"run Enzo without search by meaning: ALTER ROLE {u.username} SET enzo.pgvector = 'off'"
    )


def why(exc: BaseException, url: str) -> str | None:
    """What went wrong reaching the database at ``url``, and how to fix it; None when ``exc``
    is not one of those failures. Never shows the password."""
    from sqlalchemy.engine import make_url  # noqa: PLC0415

    try:
        u = make_url(url)
    except Exception:  # unreadable: the caller's own error says more
        return None
    return next((w for e in _causes(exc) if (w := _words(e, u)) is not None), None)


@contextlib.contextmanager
def plainly(url: str) -> Iterator[None]:
    """Around reaching the database at ``url``: when it is the user's own (``ENZO_DATABASE_URL``)
    and cannot be reached, raise :class:`DatabaseUnreachableError` with plain words instead of
    the driver's error."""
    try:
        yield
    except Exception as exc:
        words = why(exc, url) if os.environ.get(OWN) else None
        if words is None:
            raise
        raise DatabaseUnreachableError(words) from exc


async def check(url: str) -> tuple[bool, str]:
    """Connect once (waiting at most ``TIMEOUT``) and look for pgvector. ``(True, what)`` when
    Enzo can use this database, else ``(False, why)`` in ``why``'s words. Changes nothing."""
    import asyncpg  # noqa: PLC0415
    from sqlalchemy.engine import make_url  # noqa: PLC0415

    try:
        u = make_url(url)
    except Exception:  # never echo it: it holds the password
        return (
            False,
            f"{OWN} is not a URL Enzo can read: postgresql+asyncpg://user:password@host/name",
        )
    dsn = u.set(drivername="postgresql").render_as_string(hide_password=False)
    try:
        conn = await asyncpg.connect(dsn, timeout=TIMEOUT)
    except Exception as exc:  # each told in words, never the password
        other = f"Enzo cannot connect to the Postgres at {_place(u)} ({type(exc).__name__})."
        return False, why(exc, url) or other
    try:
        has_vector = await conn.fetchval(
            "SELECT EXISTS (SELECT 1 FROM pg_available_extensions WHERE name = $1)", EXTENSION
        )
        # Migration 0013 then makes search by words only (ADR 0016).
        off = await conn.fetchval("SELECT current_setting('enzo.pgvector', true) = 'off'")
    finally:
        await conn.close()
    if off:
        return True, "reachable, search by meaning off (enzo.pgvector = 'off')"
    if not has_vector:
        return False, _no_vector(u)
    return True, "reachable, with pgvector"
