"""The evidence report `enzo verify` writes: JSON for tools, Markdown for people (spec §17).

The Markdown leads with whether every box is checked: until it is, Enzo is in progress, and the
report says so (§17 "this document must say so"; docs/verification.md carries the project's
standing status, since the spec file itself is never edited).
"""

from datetime import datetime
from pathlib import Path

from pydantic import BaseModel

from enzo.evals.results import money
from enzo.paths import private_dir
from enzo.verify.rig import Spend, Status

MARK: dict[str, str] = {
    "passed": "✓ passed",
    "failed": "✗ failed",
    "error": "! error",
    "skipped": "· skipped",
}


class CheckRun(BaseModel):
    check: str
    #: The §17 line, word for word.
    box: str
    proves: str
    #: The brain it ran on ("a + b" for a check across brains).
    brain: str
    status: Status
    reason: str
    evidence: list[str] = []
    files: dict[str, str] = {}
    seconds: float
    spend: Spend = Spend()


class BrainInfo(BaseModel):
    name: str
    provider: str
    model: str
    api: str


class VerifyReport(BaseModel):
    run_id: str
    enzo_version: str
    tasks_version: str
    started_at: datetime
    finished_at: datetime
    #: A scripted brain played the model: Enzo's machinery is checked, no model is.
    scripted: bool
    brains: list[BrainInfo]
    results: list[CheckRun]

    def boxes(self) -> list[tuple[str, str, Status]]:
        """Each check run: its name, its box and its status over every brain it ran on.

        Failed if it failed anywhere; passed only if it passed everywhere; else skipped."""
        out: list[tuple[str, str, Status]] = []
        for name in dict.fromkeys(r.check for r in self.results):
            runs = [r for r in self.results if r.check == name]
            states = {r.status for r in runs}
            status: Status = (
                "error"
                if "error" in states
                else "failed"
                if "failed" in states
                else "passed"
                if states == {"passed"}
                else "skipped"
            )
            out.append((name, runs[0].box, status))
        return out

    @property
    def ok(self) -> bool:
        return all(s in ("passed", "skipped") for _, _, s in self.boxes())


def markdown(report: VerifyReport, total_boxes: int = 12) -> str:
    boxes = report.boxes()
    checked = sum(s == "passed" for _, _, s in boxes)
    names = [b.name for b in report.brains]
    if report.scripted:
        status = (
            f"**Scripted run:** {checked} of {len(boxes)} checks passed with a scripted brain. "
            "That proves Enzo's own machinery (loop, tools, approvals, store, schedule, helpers, "
            "compaction), not a model: the §17 boxes need `enzo verify --brain all` on real models."
        )
    elif checked == total_boxes:
        status = f"**All {total_boxes} §17 boxes checked with evidence** on {', '.join(names)}."
    else:
        status = (
            f"**Enzo is in progress:** {checked} of {total_boxes} §17 boxes checked with evidence "
            f"on this run ({', '.join(names)})."
        )
    spend = sum((r.spend for r in report.results), Spend())
    lines = [
        f"# Enzo build verification · {report.run_id}",
        "",
        status,
        "",
        f"Enzo {report.enzo_version} · verify tasks v{report.tasks_version} · "
        f"{report.started_at:%Y-%m-%d %H:%M} to {report.finished_at:%H:%M} UTC · "
        f"{spend.calls} model calls, {spend.input_tokens:,} tokens in, "
        f"{spend.output_tokens:,} out, cost {money(spend.cost_usd, spend.plan)}",
        "",
        "Brains: "
        + ", ".join(f"{b.name} ({b.provider}/{b.model}, {b.api})" for b in report.brains),
        "",
        "| §17 box | Check | " + " | ".join(names) + " | Time | Cost |",
        "|---|---|" + "---|" * len(names) + "---|---|",
    ]
    for name, box, _status in boxes:
        runs = [r for r in report.results if r.check == name]
        cells = []
        for brain in names:
            own = next((r for r in runs if brain in r.brain.split(" + ")), None)
            cells.append(MARK[own.status] if own else "—")
        took = sum(r.seconds for r in runs)
        cost = sum((r.spend for r in runs), Spend())
        lines.append(
            f"| {box.split(':', 1)[0]} | `{name}` | {' | '.join(cells)} | {took:.1f} s | "
            f"{money(cost.cost_usd, cost.plan)} |"
        )
    for r in report.results:
        lines += [
            "",
            f"## {r.box.split(':', 1)[0]} · `{r.check}` · {r.brain}: {MARK[r.status]}",
            "",
            f"> {r.box}",
            "",
            f"{r.reason}. *Proves:* {r.proves}",
            "",
            f"{r.seconds:.1f} s · {r.spend.calls} model calls · {r.spend.input_tokens:,} in / "
            f"{r.spend.output_tokens:,} out · cost {money(r.spend.cost_usd, r.spend.plan)}",
            "",
        ]
        for e in r.evidence:
            if e.startswith("|") and not lines[-1].startswith("|"):
                lines.append("")  # a table needs a blank line before it
            lines.append(e if e.startswith("|") else f"- {e}")
        if r.files:
            lines += ["", "Files: " + ", ".join(f"[{k}]({p})" for k, p in r.files.items())]
    return "\n".join(lines) + "\n"


def save(report: VerifyReport, folder: Path) -> tuple[Path, Path]:
    """``report.json`` and ``report.md`` in the run's folder, readable by the user only."""
    private_dir(folder)
    paths = folder / "report.json", folder / "report.md"
    for path, text in zip(paths, (report.model_dump_json(indent=2), markdown(report)), strict=True):
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.chmod(0o600)
        tmp.replace(path)
    return paths
