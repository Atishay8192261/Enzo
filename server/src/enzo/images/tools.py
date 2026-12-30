"""Looking at an image (ADR 0033): one from earlier in the chat, whose bytes a summary no longer
sends, by its id; or a picture file in the Enzo folder, by its path."""

import dataclasses
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from enzo.brain.models import IMAGE_ID_PATTERN
from enzo.context import brain_var, conversation_var
from enzo.images.store import MAX_BYTES, ImageError, ImageStore, StoredImage
from enzo.tools.files import FileToolError, Workspace
from enzo.tools.registry import ImageResult, Tool, plain_words, tool

TOOL_NAME = "view_image"


class ViewParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    image: str = Field(
        min_length=1,
        max_length=1000,
        description="An image's id (img_3fa2c1d4e5f60718), or a picture's path in the Enzo "
        "folder (receipts/lunch.png).",
    )


class Viewed(ImageResult):
    id: str
    width: int
    height: int
    #: Where it came from: "an image the user pasted", "a screenshot Enzo took".
    source: str


def image_tools(store: ImageStore, workspace: Path) -> list[Tool[Any, Any]]:
    files = Workspace(workspace)

    async def from_folder(path: str) -> StoredImage:
        """Kept like any image a tool takes: cleaned, and gone with its chat."""
        try:
            return await store.keep_async(
                files.read_bytes(path, MAX_BYTES),
                source="tool",
                name=path,
                tool=TOOL_NAME,
                brain=brain_var.get(),
                chat=conversation_var.get(),
            )
        except ImageError as exc:
            raise FileToolError(str(exc)) from exc

    @tool(
        name=TOOL_NAME,
        description=(
            "Look at an image: one from earlier in this chat by its id (an earlier summary "
            "lists them), or a picture in the Enzo folder by its path. It comes with the result."
        ),
        activity=_looking,
        # A picture can carry words someone else wrote.
        untrusted_output=True,
        local_output=True,
        reads=True,
    )
    async def view_image(params: ViewParams) -> Viewed:
        if re.fullmatch(IMAGE_ID_PATTERN, params.image):
            stored = store.get(params.image)
            if stored is None:
                msg = f"there is no image {params.image}"
                raise LookupError(msg)
            source = stored.words
        else:
            stored = await from_folder(params.image)
            source = f"{params.image} in the Enzo folder"
        return Viewed(
            id=stored.id,
            width=stored.width,
            height=stored.height,
            source=source,
            images=(stored.part(),),
        )

    return [dataclasses.replace(view_image, needs_vision=True, keep_whole=True)]


def _looking(params: ViewParams) -> str:
    if re.fullmatch(IMAGE_ID_PATTERN, params.image):
        return "Looking at an earlier image"
    return f"Looking at {plain_words(Path(params.image).name, 60)}"
