"""Fixtures for the people tests: stores for people and tracked items, on the test database."""

from pathlib import Path

import pytest

from enzo.people import People, Tracked
from enzo.schedule import Schedule
from enzo.store.repository import Store


@pytest.fixture
def people(store: Store, tmp_path: Path) -> People:
    return People(store.engine, tmp_path / "Enzo")


@pytest.fixture
def tracked(store: Store) -> Tracked:
    return Tracked(store.engine)


@pytest.fixture
def schedule(store: Store) -> Schedule:
    return Schedule(store.engine)
