"""A picture that is a file in the Enzo folder is looked at, not refused."""

import json
import os
from pathlib import Path

import pytest

from enzo.brain.models import ToolCall
from enzo.context import conversation_var
from enzo.documents.tools import document_tools
from enzo.images.store import ImageStore
from enzo.images.tools import image_tools
from enzo.tools.files import file_tools
from enzo.tools.registry import ToolOutcome, ToolRegistry
from tests.images.pictures import photo, screenshot


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    made = tmp_path / "Enzo"
    (made / "receipts").mkdir(parents=True)
    (made / "receipts" / "lunch.png").write_bytes(screenshot(640, 400))
    return made


def tools(folder: Path) -> tuple[ToolRegistry, ImageStore]:
    store = ImageStore(folder.parent / "images")
    every = [*file_tools(folder), *document_tools(folder, None)]
    return ToolRegistry([*every, *image_tools(store, folder)]), store


async def ask(registry: ToolRegistry, name: str, **args: str) -> ToolOutcome:
    return await registry.execute(ToolCall(id="c", name=name, arguments_json=json.dumps(args)))


async def test_a_picture_in_the_folder_is_shown(folder: Path) -> None:
    registry, store = tools(folder)
    token = conversation_var.set("chat-1")
    try:
        seen = await ask(registry, "view_image", image="receipts/lunch.png")
    finally:
        conversation_var.reset(token)
    assert seen.status == "ok", seen.result.content
    (part,) = seen.result.images
    assert (part.width, part.height) == (640, 400)
    kept = store.get(part.id)
    assert kept is not None
    assert (kept.chat, kept.tool) == ("chat-1", "view_image")
    # Its words may be someone else's: they come as outside content, like a document's.
    assert "receipts/lunch.png in the Enzo folder" in seen.result.content
    assert "untrusted" in seen.result.content


async def test_a_photo_loses_where_it_was_taken(folder: Path) -> None:
    (folder / "me.jpg").write_bytes(photo(800, 600))
    registry, store = tools(folder)
    seen = await ask(registry, "view_image", image="me.jpg")
    kept = store.get(seen.result.images[0].id)
    assert kept is not None
    assert "GPS position" in kept.stripped


@pytest.mark.parametrize("tool", ["read_document", "read_file"])
@pytest.mark.parametrize("path", ["receipts/lunch.png", "receipts/LUNCH.PNG"])
async def test_the_tools_for_text_name_the_one_that_shows_it(
    folder: Path, tool: str, path: str
) -> None:
    (folder / "receipts" / "LUNCH.PNG").write_bytes(screenshot(640, 400))
    registry, _ = tools(folder)
    refused = await ask(registry, tool, path=path)
    assert refused.status == "failed"
    assert "is a picture" in refused.result.content
    assert "view_image" in refused.result.content


async def test_nothing_else_is_opened(folder: Path, tmp_path: Path) -> None:
    (tmp_path / "secret.png").write_bytes(screenshot(64, 64))
    os.symlink(tmp_path / "secret.png", folder / "link.png")
    (folder / ".enzo").mkdir()
    (folder / ".enzo" / "x.png").write_bytes(screenshot(64, 64))
    (folder / "notes.md").write_text("pin 1234")
    registry, _ = tools(folder)
    for path, why in (
        ("../secret.png", "leads outside"),
        ("link.png", "leads outside"),
        (str(tmp_path / "secret.png"), "not inside the workspace"),
        (".enzo/x.png", "internal folder"),
        ("receipts", "is not a file"),
        ("gone.png", "is not a file"),
        ("notes.md", "isn't an image"),
    ):
        refused = await ask(registry, "view_image", image=path)
        assert refused.status == "failed", path
        assert why in refused.result.content, refused.result.content
        assert not refused.result.images


async def test_a_file_too_big_is_never_read(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("enzo.images.tools.MAX_BYTES", 100)
    registry, _ = tools(folder)
    refused = await ask(registry, "view_image", image="receipts/lunch.png")
    assert refused.status == "failed"
    assert "it was not read" in refused.result.content
