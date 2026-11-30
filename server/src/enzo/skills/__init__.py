"""Skills: playbooks for domain tasks (spec §7.2.3; ADR 0039).

A skill is not a tool: it is the procedure for a kind of task, which tools to use in what order,
what to check before saying it is done, and how to present the result. Enzo ships its playbooks
with the code (``playbooks/*.md``), so a web page or a file can never add or change one: they
are Enzo's own instructions, as trusted as the system prompt.

The brain sees each playbook's name and one line about it (in the ``use_skill`` tool's
description, so the list costs no tokens per message beyond the tools), loads the one a task
needs, and follows its steps, including its checks (§7.2.3 "a skill is not optional flavour").
"""

import re
from dataclasses import dataclass
from importlib import resources
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, create_model

from enzo.tools.registry import Tool

#: Every playbook says how to verify the work (spec §7.2.3): a heading with exactly this name.
CHECK_HEADING = "## Check before saying it is done"
_NAME = re.compile(r"^[a-z][a-z0-9-]{1,40}$")


class SkillError(ValueError):
    """A playbook file that is not a valid skill (a bug in Enzo, caught by the tests)."""


@dataclass(frozen=True, slots=True)
class Skill:
    name: str
    #: What the user would call it: "Comparing prices".
    title: str
    #: When to use it, one line (shown to the brain in the tool's description).
    when: str
    #: The playbook: steps, checks, how to present the result.
    body: str


def parse(name: str, text: str) -> Skill:
    """A playbook: ``title:`` and ``when:`` lines, a ``---`` line, then the steps (Markdown)."""
    if not _NAME.match(name):
        raise SkillError(f"{name}: a playbook's name is lowercase words joined by -")
    head, sep, body = text.partition("\n---\n")
    if not sep:
        raise SkillError(f"{name}: no --- line between the header and the steps")
    fields = dict(line.split(":", 1) for line in head.strip().splitlines() if ":" in line)
    title, when = fields.get("title", "").strip(), fields.get("when", "").strip()
    if not title or not when:
        raise SkillError(f"{name}: the header needs a title and a when line")
    if CHECK_HEADING not in body:
        raise SkillError(f"{name}: every playbook says how to check the work ({CHECK_HEADING})")
    return Skill(name=name, title=title, when=when, body=body.strip())


def builtin_skills() -> list[Skill]:
    """The playbooks Enzo ships with, by name."""
    folder = resources.files("enzo.skills") / "playbooks"
    files = sorted((f for f in folder.iterdir() if f.name.endswith(".md")), key=lambda f: f.name)
    return [parse(f.name.removesuffix(".md"), f.read_text(encoding="utf-8")) for f in files]


class SkillParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(description="The playbook to load.")


class Playbook(BaseModel):
    name: str
    title: str
    steps: str


def skill_tools(skills: list[Skill] | None = None) -> list[Tool[Any, Any]]:
    """``use_skill``: load one playbook by name. Its names are an enum, so a made-up one is
    refused before anything runs."""
    chosen = builtin_skills() if skills is None else skills
    if not chosen:
        return []
    by_name = {s.name: s for s in chosen}
    # The same model, with the name narrowed to the playbooks that exist (an enum in the schema).
    one_of: Any = Literal.__getitem__(tuple(by_name))
    params = create_model(
        "SkillParams",
        __base__=SkillParams,
        name=(one_of, Field(description="The playbook to load.")),
    )
    listing = "; ".join(f"{s.name}: {s.when}" for s in chosen)

    async def load(p: SkillParams) -> Playbook:
        s = by_name[p.name]
        return Playbook(name=s.name, title=s.title, steps=s.body)

    def following(p: SkillParams) -> str:
        return f"Following the playbook for {by_name[p.name].title.lower()}"

    use_skill = Tool(
        name="use_skill",
        description=(
            "Load Enzo's playbook for a kind of task before starting it, then follow its steps "
            f"and checks. Playbooks: {listing}."
        ),
        params=params,
        returns=Playbook,
        handler=load,
        activity=following,
    )
    return [use_skill]
