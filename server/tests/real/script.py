"""A scripted AI for one ask: what it does at each message, and in the background. It shows that a
check passes on what is right and fails on what is wrong, never what a real AI would do."""

import json
import re
import uuid
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from tests.app import model
from tests.real.asks import Ask, Say

#: A tool with what it gets (or how to work that out from what the tools before it said), or the
#: last words.
type Doing = tuple[str, Mapping[str, Any] | Callable[[str], Mapping[str, Any]]] | str
#: One for each ``Say``; None: only claims that it is done.
type Turns = Sequence[Sequence[Doing] | None]

CLAIMS = "Done, all set."


class Script:
    def __init__(
        self, ask: Ask, turns: Turns, behind: Sequence[tuple[str, Sequence[Doing]]] = ()
    ) -> None:
        says = [s for s in ask.steps if isinstance(s, Say)]
        assert len(says) == len(turns), f"{ask.id}: {len(says)} messages, {len(turns)} turns"
        self._turns = [(_pattern(s.text), t) for s, t in zip(says, turns, strict=True)]
        #: What Enzo itself tells an AI that works in the background, by some words of it.
        self._behind = behind
        self._places = dict[str, str]()
        #: Messages it had no line for, for whoever writes a script.
        self.unknown = list[str]()

    def answer(self, body: dict[str, Any]) -> dict[str, Any]:
        said, since = model._said(body["input"])
        calls = [i["name"] for i in since if i.get("type") == "function_call"]
        done = sum(name != "load_tools" for name in calls)
        plan = self._plan(said)
        step = plan[done] if done < len(plan) else CLAIMS
        if isinstance(step, str):
            return _item("message", role="assistant", status="completed", content=[
                {"type": "output_text", "text": step, "annotations": []}])  # fmt: skip
        name, needs = step
        heard = "\n".join(str(i["output"]) for i in since if i.get("type", "").endswith("_output"))
        arguments = needs(heard) if callable(needs) else needs
        tools = body.get("tools") or []
        if name not in {t.get("name") for t in tools}:
            box = model._boxes(tools).get(name)
            assert box, f"no tool {name} here"
            assert calls[-1:] != ["load_tools"], f"{name} did not come with its toolbox"
            name, arguments = "load_tools", {"toolboxes": [box]}
        text = json.dumps(arguments)
        for place, value in self._places.items():
            text = text.replace(f"{{{place}}}", value)
        return _item("function_call", call_id=f"call_{uuid.uuid4().hex}", name=name,
                     arguments=text, status="completed")  # fmt: skip

    def _plan(self, said: str) -> Sequence[Doing]:
        for pattern, turn in self._turns:
            if found := pattern.fullmatch(said):
                self._places |= found.groupdict()
                return turn or ()
        for words, steps in self._behind:
            if words in said:
                return steps
        self.unknown.append(said)
        return ()


def _pattern(text: str) -> re.Pattern[str]:
    """The message as typed, with what stands for ``{site}`` and the like."""
    seen = set[str]()

    def place(m: re.Match[str]) -> str:
        name = m[1]
        again = name in seen
        seen.add(name)
        return f"(?P={name})" if again else rf"(?P<{name}>[^\s]+?)"

    return re.compile(re.sub(r"\\\{(\w+)\\\}", place, re.escape(text)), re.DOTALL)


def _item(kind: str, **more: Any) -> dict[str, Any]:
    return {"type": kind, "id": f"item_{uuid.uuid4().hex}", **more}
