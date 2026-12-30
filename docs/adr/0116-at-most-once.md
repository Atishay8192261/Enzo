# ADR 0116 — At most once: what a crash may repeat, and what it may lose

- **Status:** Accepted (2026-12-23). Issues #419 and #433.
- **Spec:** §3 step 7, §6.1, §12.3. Builds on ADR 0005 (saving turns), 0015 (chats never get stuck), 0028 (helpers).

## Context

Enzo was killed with `kill -9` at each moment of a turn, with a stand-in mail server that counts. A turn was saved when it
ended, and a step after it had run. So:

- One yes sent the email twice: in a chat (the app goes on after a yes), and in a helper and a scheduled task with no click.
- After the next message the model was told the step was "not run", which was false, and did it again.
- A kill in the middle of a reply lost the user's message, the reply, and a new chat altogether.

## Decision

1. **A step is on record before it runs.** `started_calls` holds the call, its approval and its words, in the same save as the
   history that asks for it. No record, no run. The save of its result removes it. A second record for the same call is an
   error of the database, not a check in the code.
2. **After a crash, a started step is "not known".** It gets the result kind `unknown`: the model may not say it worked or
   failed. The user reads what it was and that they should check, in the chat and, for a helper, in a notification.
3. **Only a tool marked `reads` may be done again by Enzo itself.** An unmarked tool changes something. After an `unknown`,
   the next step of the same tool asks on a card, with no session rule, even when it needs no yes at other times. Compared by
   tool and not by arguments, because the model words the same email differently. A yes, a no or a result settles it.
4. **A yes given but not started did not happen,** and the chat says exactly that.
5. **Every turn is saved as it goes:** the user's message before the model is asked, each step as it finishes, and the
   reply's words about once a second (`conversations.reply_so_far`). A chat whose reply is still being written is not indexed.
6. **The start settles every cut turn before anything else runs.** A helper then goes on by itself; a chat waits for the user.
7. **Closing is orderly:** the words so far are kept, no new turn starts, and a turn that had ended is written down first.
   It has 10 seconds altogether: a database that hangs is cut off, and the log names the chats that were not saved.

Saved decisions become steps in one place, `run_turn`, right before they run. A check of a yes's age belongs there.

## Alternatives

- **Asking the service whether it happened:** few can say. An idempotency key is worth adding where a service takes one.
- **Doing it again, since a missed email is worse:** a second payment or deletion is worse still, and it had one yes.

## Consequences

- One more small write before each step, and one about every second of a reply.
- Chats that 0.4.1 left with an approved, unanswered step read as "not known" after the update (migration 0044).
- A command, once started, may live on after a kill for as long as the keeper needs to end it (its own fix).
- Two Enzos on one database are not covered: the second one's start would settle the first one's running turns.
