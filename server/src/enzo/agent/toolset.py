"""Enzo's own tools, as one set: the gateway runs them for the user, and `enzo eval` runs the
same set in a throwaway workspace and database, so the evals measure what users get."""

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import httpx2

from enzo.goals import Goals, goal_tools
from enzo.memory import Memory, memory_tools
from enzo.people import People, Tracked, people_tools
from enzo.schedule import FinishedTasks, Schedule, schedule_tools
from enzo.search import OwnSearch, own_search_tool
from enzo.semantic import SemanticIndex, search_tools
from enzo.skills import skill_tools
from enzo.tools.files import file_tools
from enzo.tools.focus import in_toolbox
from enzo.tools.registry import Tool
from enzo.tools.shell import shell_tools
from enzo.tools.web import AccountSearch, Render, web_tools


def core_tools(  # noqa: PLR0913 - keyword-only, one per store
    *,
    workspace: Path,
    memory: Memory,
    schedule: Schedule,
    finished: FinishedTasks,
    goals: Goals,
    people: People,
    tracked: Tracked,
    http: httpx2.AsyncClient,
    tavily_key: Callable[[], str | None],
    tavily_account: Callable[[], AccountSearch | None] = lambda: None,
    on_set: Callable[[], None] = lambda: None,
    index: SemanticIndex | None = None,
    private: Sequence[Path] = (),
    own_search: OwnSearch | None = None,
    render: Render | None = None,
) -> list[Tool[Any, Any]]:
    """Web, files, commands, playbooks, memory, past chats, scheduling, goals, and people and
    what is tracked with them. Connectors (GitHub, Google) come and go with their accounts.

    The core is offered on every brain call: the web, memory, past chats, reminders, playbooks
    (and finishing a scheduled run). The rest come in toolboxes the brain loads when a task
    needs them (spec §3 step 2, ADR 0040)."""
    return [
        *web_tools(
            tavily_key=tavily_key,
            tavily_account=tavily_account,
            http=http,
            search_tool=own_search_tool(own_search) if own_search is not None else None,
            render=render,
        ),
        *in_toolbox("files", file_tools(workspace)),
        *memory_tools(memory),
        *(search_tools(index) if index is not None else []),
        *in_toolbox(
            "schedule",
            schedule_tools(schedule, finished, on_set=on_set),
            core=("remind", "finish_task"),
        ),
        *in_toolbox("goals", goal_tools(goals)),
        *in_toolbox("people", people_tools(people, tracked, on_set=on_set)),
        *in_toolbox("files", shell_tools(workspace, private=private)),
        *skill_tools(),
    ]
