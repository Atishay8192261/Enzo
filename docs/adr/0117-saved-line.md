# ADR 0117 — Every message and job waits in a saved line, and goes on after a crash

- **Status:** Accepted (2026-12-23) for what "Built" says; the rest is settled here and comes in its own pull requests.
  Atishay: "the messages work and nothing is lost, no context is lost".
- **Spec:** §3, §6.1, §9.2, §9.3, §9.5. **Builds on** ADR 0116 (a step is on record before it runs), 0028 (helpers), 0060
  (waiting messages), 0014 (approvals). **Changes** 0060 #4: a waiting message is kept by the gateway, not by the open page;
  and 0116 #6: after a crash a chat goes on by itself too, not only a helper.

## Context

16 tests against the real gateway on main (45e1a04a). In 14 of them a message, a reply or a job was lost, refused,
repeated or stopped: a kill or a normal stop in the middle of a reply, a message waiting behind another turn, the same
message sent again after a lost answer, an app closed right after a yes, a one-time task killed while it ran, seven jobs at
once, a job over three normal restarts, the database process dying, and closing the last window.

Others save a message before they say they have it, run one turn per chat, and go on after a restart (Claude Code's
background sessions, OpenClaw, OpenAI's background mode). Temporal and DBOS never run a finished step again; one cut in the
middle runs again unless retries are off. OpenClaw's docs say its resume "can repeat an action that had already finished".
Enzo must not: its steps send mail and buy things.

## Decisions

1. **One idea of a job: a turn in a chat.** A message, a scheduled run, a watch, a helper's brief, a card's answer: each
   is one row in `turns`, saved before anything else is done with it. `turns.id` is the one id of the job: logs, the
   ledgers and the sandboxes (ADR 0118) carry it. The line never starts a process; the sandboxes never queue or retry.
2. **States:** `waiting → running → done | failed | stopped`. A turn that ends on a card is done and holds no place. The
   answer to the last open card saves the turn that goes on, in the same transaction, so it needs no open app.
3. **Saved, then "got it".** The app makes the message's id (a UUID). The same id again never runs twice: it follows the
   turn there is, from its first event. The id belongs to its chat and its words: used for another chat or other words, it
   is refused. Work the gateway starts gets ids the gateway makes.
4. **Order.** One turn per chat at a time: first what a crash cut, then a card's answer, then the person's messages (all
   that wait, as one, ADR 0060), then Enzo's own work. No more "still finishing the last reply" for a second message.
   Messages from a script and from the person are never joined: a script never runs on a session approval (ADR 0075).
5. **An open card.** What was sent before the card waits for its answer; helpers' reports always do. A message sent after
   it means the person moved on: the card is closed as not run (#39), as before.
6. **The words are in one place.** The row holds the message only until the chat does, and lets go of it in the same
   transaction. A turn that fails before it starts puts its message in the chat, with what happened. Rows go after 7 days,
   with their chat, and at once for a temporary chat. Delete forever takes what waits with it and stops what runs. The
   picture check (ADR 0018) reads the waiting rows too. As with any deleted text, an old copy can stay in the database's
   files until it cleans up, and in backups made before.
7. **After a crash** a running turn goes on from its last saved step. It does not, and the chat says so in words from code,
   not the model, when: a step that changes something was cut in the middle (only the person can say whether to
   do it again; one marked `reads` is simply done again, ADR 0116 #3); two crashes cut the
   same turn; or it waited over a day. The crash is counted before the turn goes on, so a crash while going on counts. A
   normal stop or an update is no crash.
8. **A yes ages.** A yes that was not acted on within 10 minutes is not acted on after a restart: Enzo asks again.
9. **Late.** A message that waited over 10 minutes tells the model the time now, so "in an hour" is not read as of then.
10. **Full:** at most 20 wait in a chat. The next one is refused in plain words and stays in the app's box.

## Settled, not built yet

- **Steering:** what the person sends while Enzo works reaches the running job after its current step, and the chat shows it
  got there; "send later" waits; stop acts at once. No guessing which kind a message is. The newest words win.
- **Every window** shows the line, can edit, reorder and remove what waits, and can follow a running reply. Stop names the
  turn it means, so a second press never hits the next one. Event numbers carry the id of the run they belong to.
- **Lanes:** 6 for the person, 4 for background work, each with its own limit on what waits, so outside mail can never fill
  the person's. When a provider says "too many", background work slows first. Going on respects the spending limit.
- **A yes's age is checked right before each approved step**, a Mac that slept included, and the step is checked again
  against what its card showed.
- **Stuck:** a turn with no event for 5 minutes (or the running step's own limit) ends, and its chat says so. Waiting for a
  sandbox moves that deadline; a model that is still connected is not stuck. Until then, with no window open, 30 minutes
  without an event ends it.
- **Tried again by itself:** background turns only, before any step that changes something (ADR 0116's record says so).
- **Helpers, scheduled tasks and workflows** go on by their own rules until they move to this line; their rows from before a
  restart are closed.
- **One gateway per database**, by an advisory lock on a connection of its own. Sandboxes of a cut turn are ended and
  confirmed gone before it goes on (ADR 0118).

## Rejected

- **Redis, Celery, Temporal:** another server beside Enzo; breaks "one curl command".
- **DBOS as a library:** the closest fit, but a cut step runs again by design.
- **The page's own storage as the line:** one device only.
- **Always going on, like OpenClaw:** it can repeat an action. **Never, like before:** it loses work.

## Consequences

- A second message no longer gets a 409; `POST /turns` waits its turn and streams its reply then. A full line answers 429.
- Verified: `tests/agent/test_line.py` (each case fails on main), and the real gateway killed with `kill -9` and stopped
  with SIGTERM in the middle of a reply: the message stays and the reply is finished after the start.
