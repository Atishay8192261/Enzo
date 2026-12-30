"""How often, and how long apart, Enzo tries again by itself (ADR 0139)."""

import pytest

from enzo.tries import Tries, passes


@pytest.fixture(autouse=True)
def real_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("enzo.tries.WAITS_S", (1.0, 4.0))


def test_three_tries_further_apart_each_time() -> None:
    tries = Tries()
    assert [tries.again(), tries.again(), tries.again()] == [1.0, 4.0, None]
    assert tries.made == 3


def test_the_other_side_sets_a_longer_wait_but_never_past_the_end() -> None:
    assert Tries().again(at_least=20) == 20
    assert Tries().again(at_least=0.2) == 1.0
    assert Tries().again(at_least=61) is None
    assert Tries(give_up_s=600).again(at_least=61) is None  # nobody waits an hour for one try


def test_no_new_try_once_the_first_took_too_long(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [100.0]
    monkeypatch.setattr("enzo.tries.time.monotonic", lambda: now[0])
    tries = Tries()
    now[0] += 60  # a read that hung for a minute
    assert tries.again() is None


@pytest.mark.parametrize(
    ("status", "may"), [(500, True), (503, True), (408, True), (429, True), (404, False)]
)
def test_what_may_pass(status: int, may: bool) -> None:
    assert passes(status) is may
