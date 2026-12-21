"""The blocks a panel is drawn from (ADR 0101 #4): data, never code.

A panel holds up to six blocks of eight kinds. The apps know how to draw each one; the server
refuses anything else. Every string is plain text: it is stripped of control characters and
cut to the length its field sets (an overlong label is cut, not refused). ``**bold**`` is the
only markup, and the apps read it themselves. Counts are limits: one more row is refused.
"""

from typing import Annotated, Any, Literal, Self, cast

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, TypeAdapter, model_validator

MAX_BLOCKS = 6
MAX_LIST_ROWS = 8
MAX_TABLE_COLUMNS = 4
MAX_TABLE_ROWS = 8
MAX_BARS = 24
MAX_TILES = 4
#: A row's sparkline: at least two points make a line.
MIN_SPARK, MAX_SPARK = 2, 24
MAX_MOVES = 8


def _plain(limit: int) -> BeforeValidator:
    """One printable line, cut at ``limit`` characters with an ellipsis."""

    def clean(value: object) -> object:
        if not isinstance(value, str):
            return value  # the field's own type check refuses it
        line = " ".join("".join(c if c.isprintable() else " " for c in value).split())
        return line if len(line) <= limit else f"{line[: limit - 1].rstrip()}…"

    return BeforeValidator(clean)


# Plain text of at most N characters: ``Line`` is never empty, ``Maybe`` may be.
Line12 = Annotated[str, _plain(12), Field(min_length=1, max_length=12)]
Line16 = Annotated[str, _plain(16), Field(min_length=1, max_length=16)]
Line24 = Annotated[str, _plain(24), Field(min_length=1, max_length=24)]
Line40 = Annotated[str, _plain(40), Field(min_length=1, max_length=40)]
Line60 = Annotated[str, _plain(60), Field(min_length=1, max_length=60)]
Line280 = Annotated[str, _plain(280), Field(min_length=1, max_length=280)]
Maybe16 = Annotated[str, _plain(16), Field(max_length=16)]
Maybe24 = Annotated[str, _plain(24), Field(max_length=24)]
Maybe40 = Annotated[str, _plain(40), Field(max_length=40)]
Maybe80 = Annotated[str, _plain(80), Field(max_length=80)]


class _Block(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Summary(_Block):
    """One or two two-tone sentences."""

    type: Literal["summary"]
    text: Line280


class Change(_Block):
    #: An arrow only: the apps draw no red or green.
    direction: Literal["up", "down"]
    text: Line24


class Stat(_Block):
    """A big value with its label and, if there is one, how it changed."""

    type: Literal["stat"]
    value: Line16
    label: Line40
    change: Change | None = None


Number = Annotated[float, Field(allow_inf_nan=False)]


def _none(value: object) -> bool:
    return value is None


class Row(_Block):
    title: Line60
    detail: Maybe80 = ""
    #: Shown at the right.
    value: Maybe24 = ""
    #: A small line between the words and the value: a price over the day, steps over a week.
    #: Left out of what is stored and sent when there is none, so plain rows read as before.
    spark: list[Number] | None = Field(
        default=None, min_length=MIN_SPARK, max_length=MAX_SPARK, exclude_if=_none
    )
    #: Under the value, with an arrow only (no red or green).
    change: Change | None = Field(default=None, exclude_if=_none)


class ListBlock(_Block):
    """Up to 8 rows of title, detail and a right-hand value; each may have a sparkline and a
    change."""

    type: Literal["list"]
    rows: list[Row] = Field(min_length=1, max_length=MAX_LIST_ROWS)


class Table(_Block):
    """Up to 4 columns and 8 rows; each row has one cell per column."""

    type: Literal["table"]
    columns: list[Line24] = Field(min_length=1, max_length=MAX_TABLE_COLUMNS)
    rows: list[list[Maybe40]] = Field(max_length=MAX_TABLE_ROWS)

    @model_validator(mode="after")
    def _rows_fit(self) -> Self:
        if any(len(row) != len(self.columns) for row in self.rows):
            msg = f"every row needs exactly {len(self.columns)} cells, one per column"
            raise ValueError(msg)
        return self


class Bars(_Block):
    """Up to 24 numbers drawn as a small bar line, with a label under each end."""

    type: Literal["bars"]
    values: list[Number] = Field(min_length=1, max_length=MAX_BARS)
    first_label: Maybe16 = ""
    last_label: Maybe16 = ""


class Progress(_Block):
    """A label and how far along: ``value`` of ``max``."""

    type: Literal["progress"]
    label: Line40
    value: float = Field(ge=0, allow_inf_nan=False)
    max: float = Field(gt=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def _within(self) -> Self:
        if self.value > self.max:
            msg = "value cannot be more than max"
            raise ValueError(msg)
        return self


class Tile(_Block):
    value: Line12
    label: Line24


class Tiles(_Block):
    """Up to 4 small tiles, each a value and a label."""

    type: Literal["tiles"]
    tiles: list[Tile] = Field(min_length=1, max_length=MAX_TILES)


class Move(_Block):
    label: Line24
    #: Any unit (percent, dollars, minutes); the bars are drawn against the largest one.
    value: Number
    #: The value as words, shown at the right: "+3.1%".
    text: Maybe16 = ""


class Moves(_Block):
    """Up to 8 rows, each a bar from the middle: right for up, left for down (no red or green).
    "Today's move" for stocks, or time over or under plan."""

    type: Literal["moves"]
    label: Maybe40 = ""
    rows: list[Move] = Field(min_length=1, max_length=MAX_MOVES)


type Block = Annotated[
    Summary | Stat | ListBlock | Table | Bars | Progress | Tiles | Moves,
    Field(discriminator="type"),
]
type Blocks = Annotated[list[Block], Field(min_length=1, max_length=MAX_BLOCKS)]

_BLOCKS: TypeAdapter[list[Block]] = TypeAdapter(Blocks)


def validate_blocks(raw: object) -> list[Block]:
    """A panel's blocks, checked; raises ``ValidationError`` (its message names what is wrong)."""
    return _BLOCKS.validate_python(raw)


def dump_blocks(blocks: list[Block]) -> list[dict[str, Any]]:
    """The blocks as stored and sent: JSON-ready."""
    return cast("list[dict[str, Any]]", _BLOCKS.dump_python(blocks, mode="json"))
