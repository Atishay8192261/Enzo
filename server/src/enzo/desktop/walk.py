"""Which of a window's elements Enzo keeps, read without PyObjC so it is tested on any system.

macOS gives every element of a window, on screen or not: a list of two thousand notes is two
thousand rows, which used to fill ``MAX_NODES`` before the note itself was reached. AT-SPI on Linux
says what is showing (``enzo.desktop.atspi``); here it is worked out from the scroll areas.
"""

from bisect import bisect_left
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace

from enzo.desktop.base import Node, Rect

#: A longer list than this is not read from its start: the rows on screen are looked for first.
LONG = 50
#: So many rows in a row off screen after one that shows: the rest are too.
PAST = 5


@dataclass(frozen=True, slots=True)
class Element[E]:
    node: Node
    children: Sequence[E] = ()
    #: A scroll area: what it holds shows only inside its frame.
    scrolls: bool = False
    #: A closed menu: its items are there to read, but not on the screen.
    folded: bool = False


@dataclass(frozen=True, slots=True)
class Walked:
    nodes: tuple[Node, ...]
    #: Elements were left out: there were more than the limit.
    cut: bool
    #: A list or page goes on past what is on screen.
    more: bool


def walk[E](
    roots: Sequence[E], read: Callable[[E, int, str], Element[E] | None], limit: int
) -> Walked:
    """The elements on screen, in reading order. One that is partly scrolled away keeps the frame
    that shows, so its middle is a point a click reaches. ``read`` gives an element and what it
    holds from its depth and its path; None leaves it out."""
    nodes: list[Node] = []
    cut = more = False

    def visit(el: E, depth: int, path: str, view: Rect | None) -> bool:
        """Whether it shows."""
        nonlocal cut, more
        if len(nodes) >= limit:
            cut = True
            return False
        found = read(el, depth, path)
        if found is None:
            return True
        node = found.node
        if node.role == "menu":  # it opens over the window, wherever it was called from
            view = None
        if view is not None and node.rect is not None:
            shown = node.rect.within(view)
            if shown is None:
                more = True
                return False
            node = replace(node, rect=shown)
        nodes.append(node)
        if found.folded:
            return True
        inner = node.rect if found.scrolls and node.rect is not None else view
        first, seen, past = 0, False, 0
        long = inner is not None and len(found.children) > LONG
        if long:
            # Rows come top to bottom, so the first on screen is found without reading them all.
            def above(i: int) -> bool:
                row = read(found.children[i], depth + 1, f"{path}/{i}")
                rect = row.node.rect if row else None
                return rect is not None and inner is not None and rect.y + rect.h <= inner.y

            first = bisect_left(range(len(found.children)), True, key=lambda i: not above(i))
            more = more or first > 0
        for i in range(first, len(found.children)):
            shows = visit(found.children[i], depth + 1, f"{path}/{i}", inner)
            seen, past = seen or shows, 0 if shows else past + 1
            if long and seen and past >= PAST:
                break
        return True

    for n, root in enumerate(roots):
        visit(root, 0 if n == 0 else 1, "" if n == 0 else f"menu/{n}", None)
    return Walked(tuple(nodes), cut, more)
