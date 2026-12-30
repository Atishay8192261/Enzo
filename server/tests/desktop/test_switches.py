"""A computer task and the system's two switches (ADR 0134): asked for when a task needs them,
waited for a while, and no task ends for want of a picture."""

import uuid

import pytest

from enzo.desktop.base import DesktopError
from tests.desktop.fakes import FakeDesktop, postbox
from tests.desktop.helpers import make_desktops

OFF = "Accessibility is off."


async def test_the_page_opens_by_itself_and_the_task_goes_on_once_it_is_on() -> None:
    fake = FakeDesktop(postbox())
    fake.missing, fake.has_page = [OFF], True
    desktops = make_desktops(fake)
    desktops.switch_wait_s = 5
    asked = fake.ask

    def turned_on() -> bool:
        found = asked()
        fake.missing = []
        return found

    fake.ask = turned_on  # type: ignore[method-assign]
    assert await desktops.ready() is None
    assert fake.asked == 1


async def test_nobody_there_ends_the_wait_with_what_is_off() -> None:
    fake = FakeDesktop(postbox())
    fake.missing, fake.has_page = [OFF], True
    desktops = make_desktops(fake)
    desktops.switch_wait_s = 0.05
    with pytest.raises(DesktopError, match="Accessibility is off"):
        await desktops.start(uuid.uuid4(), "write", ["Postbox"])


async def test_a_task_starts_without_pictures_and_asks_for_them_once() -> None:
    fake = FakeDesktop(postbox())
    fake.pictures_off, fake.has_page = True, True
    desktops = make_desktops(fake)
    desktops.switch_wait_s = 0.05
    task = await desktops.start(uuid.uuid4(), "write", ["Postbox"])
    try:
        assert fake.asked == 0
        assert await desktops.ready(pictures=True) == "Pictures are off."
        assert await desktops.ready(pictures=True) == "Pictures are off."
        assert fake.asked == 1
        assert (await desktops.view(task)).screen  # the window's text is still there
    finally:
        await desktops.close_all()
