"""A wrong ENZO_DATABASE_URL is said in plain words, against a real Postgres (never mocked)."""

import asyncio
import signal
import uuid
from pathlib import Path

import asyncpg
import pytest
from sqlalchemy.engine import make_url

from enzo import cli, logs
from enzo.evals import harness
from enzo.store import reach
from enzo.store.migrate import upgrade
from enzo.store.reach import DatabaseUnreachableError
from tests.pg import ADMIN_URL

SECRET = "not-the-password-x7"


def _url(**parts: str | int) -> str:
    u = make_url(ADMIN_URL).set(drivername="postgresql+asyncpg")
    return u.set(**parts).render_as_string(hide_password=False)  # type: ignore[arg-type]


def _missing() -> tuple[str, str]:
    name = f"enzo_missing_{uuid.uuid4().hex[:8]}"
    return name, _url(database=name)


def test_a_database_that_does_not_exist_is_named_with_the_fix() -> None:
    name, url = _missing()
    usable, words = asyncio.run(reach.check(url))
    assert not usable
    host = make_url(url)
    assert words == (
        f'The database "{name}" does not exist at {host.host}:{host.port or 5432}. '
        f"Create it (createdb {name}) or fix ENZO_DATABASE_URL."
    )


def test_a_wrong_password_names_the_user_and_never_the_password() -> None:
    url = _url(password=SECRET)
    usable, words = asyncio.run(reach.check(url))
    user = make_url(url).username
    assert not usable
    assert words.startswith("Postgres at ")
    assert f'refused the user "{user}"' in words
    assert SECRET not in words


@pytest.mark.parametrize(
    ("parts", "place"),
    [({"port": 1}, ":1."), ({"host": "nowhere.invalid"}, "nowhere.invalid:")],
)
def test_nothing_answering_says_where_it_looked(parts: dict[str, str | int], place: str) -> None:
    usable, words = asyncio.run(reach.check(_url(password=SECRET, **parts)))
    assert not usable
    assert words.startswith("Nothing answers at ")
    assert place in words
    assert words.endswith("Is Postgres running there? Check ENZO_DATABASE_URL.")
    assert SECRET not in words


def test_an_unreadable_url_is_said_without_echoing_it() -> None:
    usable, words = asyncio.run(reach.check(f"::{SECRET}::"))
    assert not usable
    assert words.startswith("ENZO_DATABASE_URL is not a URL Enzo can read")
    assert SECRET not in words


def test_a_usable_database_says_so(database_url: str) -> None:
    assert asyncio.run(reach.check(database_url)) == (True, "reachable, with pgvector")


def test_without_pgvector_it_says_how_to_install_it_or_turn_it_off(
    database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(reach, "EXTENSION", "no_such_extension")
    usable, words = asyncio.run(reach.check(database_url))
    user = make_url(database_url).username
    assert not usable
    assert words.startswith("pgvector is not installed in the Postgres at ")
    assert reach.PGVECTOR in words
    assert words.endswith(f"ALTER ROLE {user} SET enzo.pgvector = 'off'")


def test_with_search_by_meaning_turned_off_pgvector_is_not_needed(
    database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(reach, "EXTENSION", "no_such_extension")
    name = make_url(database_url).database

    async def turn(value: str) -> None:
        conn = await asyncpg.connect(ADMIN_URL)
        try:
            await conn.execute(f"ALTER DATABASE \"{name}\" SET enzo.pgvector = '{value}'")
        finally:
            await conn.close()

    asyncio.run(turn("off"))
    try:
        assert asyncio.run(reach.check(database_url)) == (
            True,
            "reachable, search by meaning off (enzo.pgvector = 'off')",
        )
    finally:
        asyncio.run(turn("on"))


def test_a_missing_pgvector_deep_in_a_chain_is_found() -> None:
    url = _url()
    try:
        try:
            raise asyncpg.exceptions.FeatureNotSupportedError('extension "vector" is not available')
        except asyncpg.PostgresError as inner:
            raise RuntimeError("migration failed") from inner
    except RuntimeError as outer:
        words = reach.why(outer, url)
    assert words is not None
    assert words.startswith("pgvector is not installed")


def test_every_address_refusing_counts_as_nothing_answering() -> None:
    both = OSError(
        "Multiple exceptions: [Errno 111] Connect call failed ('::1', 1, 0, 0), "
        "[Errno 111] Connect call failed ('127.0.0.1', 1)"
    )
    words = reach.why(both, _url(port=1))
    assert words is not None
    assert words.startswith("Nothing answers at ")
    assert reach.why(OSError("disk full"), _url()) is None


def test_other_errors_are_not_explained() -> None:
    assert reach.why(ValueError("unrelated"), _url()) is None
    assert reach.why(ConnectionRefusedError(), "::not a url::") is None


def test_plainly_speaks_only_for_the_users_own_database(monkeypatch: pytest.MonkeyPatch) -> None:
    _, url = _missing()
    monkeypatch.delenv("ENZO_DATABASE_URL", raising=False)
    with pytest.raises(asyncpg.InvalidCatalogNameError), reach.plainly(url):
        asyncio.run(asyncpg.connect(url.replace("+asyncpg", "")))
    monkeypatch.setenv("ENZO_DATABASE_URL", url)
    with pytest.raises(DatabaseUnreachableError, match="does not exist"), reach.plainly(url):
        asyncio.run(asyncpg.connect(url.replace("+asyncpg", "")))
    with pytest.raises(ValueError, match="unrelated"), reach.plainly(url):
        raise ValueError("unrelated")
    with pytest.raises(DatabaseUnreachableError, match=r"^kept$"), reach.plainly(url):
        raise DatabaseUnreachableError("kept")


def test_migrating_a_missing_database_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    name, url = _missing()
    monkeypatch.setenv("ENZO_DATABASE_URL", url)
    with pytest.raises(DatabaseUnreachableError, match=f'"{name}" does not exist'):
        upgrade(url)


def test_doctor_connects_to_your_own_database(
    database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, missing = _missing()
    monkeypatch.setenv("ENZO_DATABASE_URL", missing)
    assert cli._check_database()[0] == cli.BAD  # no longer a ✓ without connecting
    assert cli._check_own_database(database_url) == (
        cli.OK,
        "Database: your own Postgres (ENZO_DATABASE_URL), reachable, with pgvector",
    )
    status, line = cli._check_own_database(missing)
    assert status == cli.BAD
    assert line.startswith("Database: The database ")


def test_enzo_serve_ends_in_one_line_not_a_traceback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    name, url = _missing()
    for kind in ("STATE", "DATA", "CONFIG"):
        monkeypatch.setenv(f"ENZO_{kind}_DIR", str(tmp_path / kind.lower()))
    monkeypatch.setenv("ENZO_DATABASE_URL", url)
    monkeypatch.setattr(signal, "signal", lambda *_: None)  # pytest keeps its own SIGTERM
    monkeypatch.setattr(logs, "configure", lambda **_: None)
    assert cli.main(["serve"]) == 1
    err = capsys.readouterr().err
    assert err.startswith(f'{cli.BAD} The database "{name}" does not exist')
    assert "Traceback" not in err


async def test_an_eval_on_an_unreachable_database_says_why_and_drops_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    url = _url(port=1)
    monkeypatch.setenv("ENZO_DATABASE_URL", url)
    with pytest.raises(DatabaseUnreachableError, match="Nothing answers at"):
        async with harness.throwaway_database(url):
            pytest.fail("no database was made")


def test_enzo_backup_says_why_it_cannot_read_your_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    name, url = _missing()
    for kind in ("STATE", "DATA", "CONFIG"):
        monkeypatch.setenv(f"ENZO_{kind}_DIR", str(tmp_path / kind.lower()))
    monkeypatch.setenv("ENZO_DATABASE_URL", url)
    assert cli.main(["backup", "--to", str(tmp_path / "backups")]) == 1
    err = capsys.readouterr().err
    assert err.startswith(f'{cli.BAD} The database "{name}" does not exist')
