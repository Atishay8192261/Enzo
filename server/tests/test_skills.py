"""Skills (spec §7.2.3, ADR 0039): playbooks Enzo ships, loaded by name, each with its checks."""

import json

import pytest

from enzo.brain import ToolCall
from enzo.skills import CHECK_HEADING, Skill, SkillError, builtin_skills, parse, skill_tools
from enzo.tools import ToolRegistry


def call(**args: object) -> ToolCall:
    return ToolCall(id="c1", name="use_skill", arguments_json=json.dumps(args))


def test_every_builtin_playbook_has_steps_checks_and_a_presentation() -> None:
    skills = builtin_skills()
    assert [s.name for s in skills] == [
        "book-a-table",
        "compare-prices",
        "fix-code",
        "meeting-notes",
        "reply-to-email",
        "research",
        "research-a-topic",
        "write-a-document",
    ]
    for s in skills:
        assert s.body.startswith("## Steps"), s.name
        assert CHECK_HEADING in s.body, s.name
        assert "## Present" in s.body, s.name
        # Plain words for the user's steps: no tool names in a title.
        assert "_" not in s.title, s.name


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("title: T\nwhen: w\n## Steps\n1.", "no --- line"),
        ("title: T\n---\n## Steps\n" + CHECK_HEADING, "title and a when"),
        ("title: T\nwhen: w\n---\n## Steps\n1. do it", "how to check the work"),
    ],
)
def test_a_playbook_without_its_parts_is_refused(text: str, why: str) -> None:
    with pytest.raises(SkillError, match=why):
        parse("some-task", text)
    with pytest.raises(SkillError, match="lowercase"):
        parse("Some_Task", f"title: T\nwhen: w\n---\n{CHECK_HEADING}")


async def test_loading_a_playbook_gives_its_steps_in_plain_words() -> None:
    registry = ToolRegistry(skill_tools())
    spec = registry.specs()[0]
    # The brain sees every playbook and when to use it, without loading any.
    for s in builtin_skills():
        assert f"{s.name}: {s.when}" in spec.description
    assert spec.parameters["properties"]["name"]["enum"] == [s.name for s in builtin_skills()]
    loaded = await registry.execute(call(name="compare-prices"))
    assert loaded.status == "ok"
    body = json.loads(loaded.result.content)
    assert body["title"] == "Comparing prices"
    assert CHECK_HEADING in body["steps"]
    # Enzo's own instructions: not fenced as outside data.
    assert not loaded.result.content.startswith("<untrusted-data")
    assert registry.activity(call(name="compare-prices")) == (
        "Following the playbook for comparing prices"
    )


async def test_a_made_up_playbook_is_refused_before_anything_runs() -> None:
    registry = ToolRegistry(skill_tools())
    refused = await registry.execute(call(name="hack-the-bank"))
    assert refused.status == "invalid_arguments"
    assert (await registry.execute(call(name="compare-prices", extra=1))).status == (
        "invalid_arguments"
    )


def test_no_playbooks_no_tool() -> None:
    assert skill_tools([]) == []
    one = Skill(name="a-task", title="A task", when="when", body=CHECK_HEADING)
    assert [t.name for t in skill_tools([one])] == ["use_skill"]
