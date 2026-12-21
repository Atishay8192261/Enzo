# ADR 0096 — Memory writes after outside content ask every time; forgetting always asks

- **Status:** Accepted (2026-12-17). Security finding, decided by Atishay 2026-12-17: "Ask me each time."
- **Spec:** §12.3 (approval gating: deleting data), §12.4 (prompt-injection defence), §6.5 (memory provenance).
- **Builds on:** ADR 0049 (session approvals and "asks every time"), ADR 0029 (what a card names).

## Context

`remember`, `note_person` and `create_goal` save persistent memory with no approval, and carry `said_by="user"`
("they said or confirmed it"). In a turn where the brain had read a web page, a file, a note, a recording or an
earlier chat, text inside it could talk the brain into saving "the user's bank is X" as if the user had said it.
Nothing in the turn showed the user, and it would shape every later answer. `forget` and `forget_person` delete data
for good with no approval, though §12.3 lists deleting data as gated.

## Decisions

1. **A run that read outside content is marked.** A turn is marked once any tool declared `untrusted_output=True`
   (the tools whose results are fenced as data, §12.4) answered in it without an error, or once fenced text is in the
   message that starts the turn or in a later result. That covers an emailed task's thread (ADR 0090), a watch's
   readings, a workflow step's earlier outputs and a helper's report. It is derived from the turn's
   own messages (the tool results after the user's last message, `ToolRegistry.read_outside_content`), so it needs no
   state, survives a pause for an approval and a resume, and a new user message starts clean. A helper's and a
   workflow step's turn run through the same loop, so each counts its own messages the same way.
2. **A tool can ask after outside content.** `asks_after_outside_content=True` on the tool: in a marked turn the
   call needs a yes on its own card, every time, and never has a session rule ("Approve for this session" is not
   offered, and no earlier grant covers it). The card names exactly what will be saved, who it is about and whether
   it is marked as the user's word or Enzo's guess. Set on `remember`, `note_person` and `create_goal`. In a turn
   that read nothing outside they run as before, with no card.
3. **Forgetting always asks.** `forget` (a memory) and `forget_person` (a person, one fact or one other name) are
   approval-gated in every turn, with a `prepare` step that looks up what goes so the card shows it: the memory's
   text, or the person with what Enzo knows about them, or the fact or name. They always ask (no session rule). A
   call for something that is not there fails with the reason and asks nothing.
4. **A no means nothing happens.** A declined card writes or deletes nothing, and the brain is told the user declined
   (the loop's usual "declined" result); asking again for the same thing in that turn is answered without a new card.

## Not covered (the user's own actions, unchanged)

- Editing `Memory.md` or `People.md` by hand: the user wrote it.
- The gateway's `DELETE /memory/{id}` (the web and terminal "forget" buttons and `/forget`): the user's own request.
- Imports of memory the user starts (ADR 0064): the user chose the file.
- Other record tools (progress on a goal, tracked items, reminders): they do not state new facts about the user, and
  the same outside-content rule can be added to them with the flag if they ever do.

## Consequences

- A user who says "read ideas.md and remember where the summary is" sees one card for the memory. The eval task
  `multistep.three_tools` now approves it (suite version 6).
- A tool description says the card is the confirmation, so the brain does not also ask in chat.

## Amendment (2026-12-18, security review M5)

The same mark now also asks before these, which change what the user set up rather than what
Enzo remembers: `remind` (a reminder arrives later in Enzo's own voice, so a page could plant
"your bank locked your card, call…"), `cancel_scheduled`, `cancel_watch`, `close_goal` and
`close_tracked_item`. Each card names the thing in words ("Cancel scheduled #3: “Call mom”").
Without outside content in the chat they run as before. `finish_task` is left alone: it runs
only inside a scheduled task, where no one is there to answer a card.
