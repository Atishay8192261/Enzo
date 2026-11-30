"""People recall rides only where it helps (ADR 0040): the user's own messages, and a helper's
brief that names the person. Scheduled runs, watches, reports coming back and workflow steps do
not carry it: it costs tokens there and nobody asked about anyone."""

import uuid

from enzo.agent.service import ConversationService, Origin, TurnMeta, TurnPlan
from enzo.brain import Message
from enzo.brain.fake import ScriptedBrain
from enzo.people import People, Tracked
from enzo.schedule import Schedule
from enzo.store.repository import Store
from tests.people.helpers import part, people_part, service

ASK = "Priya, my sister, asked about the trip: what does she like?"


class Planner:
    """Plans every chat like a workflow step (its own tools only), or like any helper."""

    def __init__(self, tools: tuple[str, ...] | None) -> None:
        self.tools = tools

    async def plan(self, conversation_id: uuid.UUID, *, message: bool) -> TurnPlan:
        return TurnPlan(tools=self.tools)

    async def step_saved(self, conversation_id: uuid.UUID) -> None:
        return None

    async def turn_done(self, conversation_id: uuid.UUID, plan: TurnPlan, outcome: object) -> None:
        return None


async def sent(svc: ConversationService, text: str, origin: Origin) -> None:
    chat = await svc.store.create_conversation()
    events = await svc.send(chat, text, TurnMeta(timezone="UTC"), origin=origin)
    async for _ in events:
        pass


async def known(people: People) -> None:
    await people.note(name="Priya", relation="sister", aliases=["Pri"], facts=[])
    await people.note(name="Sam", relation="manager")


async def test_people_ride_only_with_the_users_own_messages_and_briefs_that_name_them(
    store: Store, people: People, tracked: Tracked, schedule: Schedule
) -> None:
    await known(people)
    brain = ScriptedBrain([Message.assistant("ok")] * 8)
    svc = service(store, people, tracked, brain, schedule)
    for origin in ("user", "schedule", "watch", "handoff", "brief"):
        await sent(svc, ASK, origin)
    # A brief that names no one gets no one, even "my sister" (a brief names who it is about).
    await sent(svc, "Find a gift for my sister's birthday under $50.", "brief")
    await sent(svc, "Ask Pri which dates work.", "brief")  # another name she goes by
    carried = [people_part(c.messages[-1]) for c in brain.calls]
    user, schedule_run, watch, handoff, brief, unnamed, by_alias = carried
    assert "#1 Priya" in user
    assert (schedule_run, watch, handoff) == ("", "", "")
    assert "#1 Priya" in brief
    assert "#2 Sam" not in brief
    assert unnamed == ""
    assert "#1 Priya" in by_alias


async def test_a_workflow_step_never_carries_people(
    store: Store, people: People, tracked: Tracked, schedule: Schedule
) -> None:
    await known(people)
    brain = ScriptedBrain([Message.assistant("ok")] * 2)
    svc = service(store, people, tracked, brain, schedule)
    svc.planner = Planner(tools=("note_person",))
    await sent(svc, ASK, "brief")
    svc.planner = Planner(tools=None)  # a helper's own chat: its brief names Priya
    await sent(svc, ASK, "brief")
    step, helper = (people_part(c.messages[-1]) for c in brain.calls)
    assert step == ""
    assert "#1 Priya" in helper


async def test_people_md_edits_wait_for_the_users_own_message(
    store: Store, people: People, tracked: Tracked, schedule: Schedule
) -> None:
    """A scheduled run must not use up the note about the user's hand edits: the user would
    never hear what was not saved."""
    await known(people)
    assert people.file is not None
    body = people.file.read_text()
    people.file.write_text(body.replace("Priya", "Priya Shah", 1))
    brain = ScriptedBrain([Message.assistant("ok")] * 2)
    svc = service(store, people, tracked, brain, schedule)
    await sent(svc, "Check the weather.", "schedule")
    await sent(svc, "Hi", "user")
    background, user = (part(c.messages[-1], "People.md was edited") for c in brain.calls)
    assert background == ""
    assert user.startswith("People.md was edited by hand")
