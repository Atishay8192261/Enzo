"""Postgres's own tools get the database's password in their environment, not their arguments:
arguments show in ``ps`` to every local user (security review, lows)."""

import pytest

from enzo.deploy.move import libpq, pg_env

URL = "postgresql+asyncpg://enzo:p%40ss%20word@db.local:5432/enzo"


def test_the_password_stays_out_of_the_arguments() -> None:
    assert libpq(URL) == "postgresql://enzo@db.local:5432/enzo"


def test_the_password_goes_in_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KEEP", "1")
    env = pg_env(URL)
    assert env["PGPASSWORD"] == "p@ss word"
    assert env["KEEP"] == "1"


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+asyncpg://postgres:@/enzo?host=/tmp/x/postgres",  # the bundled one
        "postgresql://enzo@db.local/enzo",
    ],
)
def test_a_url_without_a_password_is_kept(url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PGPASSWORD", raising=False)
    out = libpq(url)
    assert out.startswith("postgresql://")
    assert out.endswith(url.split("://", 1)[1].replace("postgres:@", "postgres@"))
    assert "PGPASSWORD" not in pg_env(url)
