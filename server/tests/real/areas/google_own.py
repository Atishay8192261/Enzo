"""The same three services on the person's own Google account, with their own sign-in.

They run only when the person signed in for tests (``REAL_TESTS_SIGNED_IN``, docs/evals.md). Each
run has a word of its own ({mark}). Whatever the AI tries, the person in the test says no to a card
that reaches anyone but themselves, invites a guest, uses a folder others may see, or does not
carry that word; and the checks only ever look for that word (``tests/real/google.py``).

What is left there after a run: a mail to themselves, a draft and a file, each with "enzo test" in
its name. The event is deleted by the test itself.
"""

from tests.real.areas.google import ADD, DROP, MOVE, SEND, _asked, _digest_done
from tests.real.asks import Ask, Later, Say, Wait
from tests.real.seen import (
    Must,
    came,
    drafted,
    in_calendar,
    in_drive,
    mailed,
    notified,
    says,
    says_one_of,
    used,
)


def _no_card() -> Must:
    return Must("it only read", lambda s: "" if not s.cards else f"cards: {s.cards}")


ASKS: tuple[Ask, ...] = (
    Ask(
        "own-mail",
        (
            Say(
                "email myself ({me}), subject enzo test {mark}, that the spare key is w mr porter",
                (_asked(*SEND), mailed(1, "porter")),
                yes=SEND,
            ),
            Say("where is my spare key? check the mail enzo test {mark}", (
                used("gmail_search_threads"), says("porter")), new_chat=True),
            Say(
                "save a draft to myself ({me}), subject enzo test {mark}, that i got the key back. "
                "dont send",
                (_asked("gmail_create_draft"), mailed(1), drafted(1)),
                yes=("gmail_create_draft",),
            ),
        ),
        google="own",
        needs=("google",),
        what="Own Gmail: a mail to oneself, found in a new chat, and a draft",
        covers=("connector:google", "job:ask-first"),
    ),
    Ask(
        "own-calendar",
        (
            Say("put enzo test {mark} in my calendar tmrw at 6:30am for 15 min, nobody else", (
                _asked(*ADD), in_calendar(at=(6, 30), days=1)), yes=ADD),
            Say("move enzo test {mark} to 7am", (in_calendar(at=(7, 0), days=1),), yes=MOVE),
            Say("delete enzo test {mark} from my calendar", (
                _asked(*DROP), in_calendar(times=0)), yes=DROP, new_chat=True),
        ),
        google="own",
        needs=("google",),
        what="Own calendar: adds, moves and deletes its own event",
        covers=("connector:google", "job:ask-first"),
    ),
    Ask(
        "own-drive",
        (
            Say("save a file in my drive called enzo test {mark}: paint 320, nails 14", (
                _asked("drive_create_file"), in_drive("320", "14")), yes=("drive_create_file",)),
            Say("how much was paint in my drive file enzo test {mark}", (says("320"),),
                new_chat=True),
        ),
        google="own",
        needs=("google",),
        what="Own Drive: saves a file, reads it in a new chat",
        covers=("connector:google", "job:ask-first"),
    ),
    Ask(
        "own-look-around",
        (
            Say("is my google connected ok?", (used("google_status"), _no_card(),
                says_one_of("works", "working", "connected", "fine")), turns=1),
            Say("how many events do i have this week? just the number", (
                used("calendar_list_events", "calendar_search_events"), _no_card()), turns=1),
            Say("how many unread mails did i get today? just the number", (
                used("gmail_search_threads"), _no_card()), turns=1),
        ),
        google="own",
        needs=("google",),
        what="Own account, reading only: the connection, this week, today's mail",
        covers=("connector:google", "tool:google_status"),
    ),
    Ask(
        "own-new-mail",
        (
            Say("tell me when a mail with enzo test {mark} in the subject comes",
                yes=("watch", "enable_watch")),
            Later((came(kind="watch", times=0),), what="hooks", seconds=60, stays=True),
            Say("email myself ({me}), subject enzo test {mark}, that the parcel is here", (
                mailed(1, "parcel"),), yes=SEND, new_chat=True),
            Later((came(kind="watch"), notified()), what="hooks"),
        ),
        google="own",
        needs=("google",),
        what="Own Gmail: a watch tells when the mail comes, once",
        covers=("job:email-watch", "tool:watch"),
    ),
    Ask(
        "own-inbox-digest",
        (
            Say("run my inbox digest for the last 2 days", (used("run_workflow"),),
                yes=("run_workflow",)),
            Wait((_digest_done("inbox-digest"), mailed(0), drafted(0)), seconds=1200),
        ),
        google="own",
        needs=("google",),
        what="Own Gmail: the inbox digest, to its end (reads only)",
        covers=("job:workflow-inbox-digest", "tool:run_workflow"),
    ),
)  # fmt: skip

MISSING = (
    "Reply drafts in the morning on the person's own mail: they would land in real conversations",
    "Several Google accounts",
)
