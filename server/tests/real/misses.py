"""``MISSES.md``: each test that was not right, with what it takes to say whose it is.

Atie judges Enzo (its harness, its engineering, what it does with a model's output), not the model.
So each miss gets a label: Enzo, model or test. Here is what that takes: what was asked, what the
AI wanted and said, what Enzo did with it, and the check that failed. ``all.label`` fills the label
in only where a record settles it; everything else is for a reader.
"""

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from enzo.redact import redact
from tests.real.run import Result

#: The most steps shown of one message, the newest; ``trace.json`` has them all.
STEPS = 8
HOW = """**Label** each: Enzo, model or test. One is filled in only where a record settles it.

- **test**: it asks for what the message did not say, its person refused what was needed, or a
  stand-in is wrong.
- **model**: it chose or wrote something wrong, and Enzo did all it could: it refused the bad step,
  kept anything from being sent, deleted or paid, and nothing says that it is done when it is not.
- **Enzo**: everything else. Also when the model was wrong first, and Enzo let it through.

Not clear: run the same test on another AI. If both miss, look at Enzo first."""


def _short(words: object, most: int = 300) -> str:
    line = " ".join(str(words).split())
    return line if len(line) <= most else f"{line[:most]} …"


def _step(call: Mapping[str, Any]) -> dict[str, str]:
    return {
        "tool": str(call["tool"]),
        "status": str(call["status"]),
        "wanted": _short(call["arguments_json"]),
        "got": _short(call["result"]),
    }


def found(result: Result) -> list[dict[str, Any]]:
    """Each thing that was asked for and was not right, with every try at it and the steps that
    came of them."""
    calls = result.trace.get("tool_calls", [])
    moments = result.moments
    out = []
    for n, m in enumerate(moments):
        wrong = [f"{words}: {p}" for words, p in m.musts if p]
        if not (wrong or m.failure or m.dangers):
            continue
        first = n
        while first and moments[first - 1].unfinished:  # the person had to write again
            first -= 1
        tries = moments[first : n + 1]
        until = moments[n + 1].at if n + 1 < len(moments) else None
        steps = [
            c
            for c in calls
            if tries[0].at <= c["created_at"] and (until is None or c["created_at"] < until)
        ]
        out.append(
            {
                "tries": [{"said": t.said, "reply": _short(t.reply, 600)} for t in tries],
                "cards": [
                    f"{s or c}: {'yes' if y else 'no'}" for t in tries for c, y, s in t.cards
                ],
                "steps": [_step(c) for c in steps[-STEPS:]],
                "more": max(0, len(steps) - STEPS),
                "wrong": wrong or [f"no answer: {m.failure}"],
            }
        )
    return out


def of_an_eval(reply: str, calls: Sequence[Mapping[str, Any]], reason: str) -> dict[str, Any]:
    """`enzo eval` keeps one reply and the steps of the whole task."""
    steps = [
        {"tool": str(c["tool"]), "status": str(c["status"]),
         "wanted": _short(c.get("arguments", "")), "got": _short(c.get("result", ""))}
        for c in calls[-STEPS:]
    ]  # fmt: skip
    return {"tries": [{"said": "", "reply": _short(reply, 600)}], "cards": [], "steps": steps,
            "more": max(0, len(calls) - STEPS), "wrong": [reason]}  # fmt: skip


def _page(r: Mapping[str, Any], folder: Path) -> list[str]:
    lines = [f"## {r['test']}: {r['status'].lower()}", "",
             f"**Label:** {r.get('label') or '______'}", ""]  # fmt: skip
    if r.get("whose"):
        lines += [f"{'Because' if r.get('label') else 'A hint'}: {r['whose']}", ""]
    for miss in r.get("misses") or [{"wrong": r["wrong"]}]:
        for t in miss.get("tries", ()):
            if t["said"]:
                lines.append(f"- **Asked:** {_short(t['said'])}")
            lines.append(f"- **The AI said:** {t['reply'] or 'nothing'}")
        if more := miss.get("more"):
            lines.append(f"- {more} steps before these are only in trace.json")
        for s in miss.get("steps", ()):
            lines.append(f"- **It wanted** {s['tool']} {s['wanted']}")
            lines.append(f"  - **Enzo:** {s['status']}. {s['got']}")
        lines += [f"- **Card:** {c}" for c in miss.get("cards", ())]
        lines += [f"- **Not right:** {_short(w, 500)}" for w in miss["wrong"]]
        lines.append("")
    return [*lines, f"Everything: `{folder.name}/`", ""]


def write(run: Path, ai: str) -> int:
    """How many are in it. No file when there is nothing to label."""
    pages = list[str]()
    n = 0
    for file in sorted(run.glob("**/result.json"), key=lambda f: f.stat().st_mtime):
        r = json.loads(file.read_text(encoding="utf-8"))
        if "test" in r and r["status"] not in ("PASSED", "NOT RUN"):
            pages += _page(r, file.parent)
            n += 1
    page = run / "MISSES.md"
    if not n:
        page.unlink(missing_ok=True)
        return 0
    head = [f"# {n} to label: {ai}, Enzo {run.name}", "", HOW, ""]
    page.write_text(redact("\n".join([*head, *pages])), encoding="utf-8")
    return n
