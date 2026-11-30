# ADR 0036 — The people in the user's life, and what they track, as records

- **Status:** Accepted (2026-11-30).
- **Spec:** §6.4 ("goals, tracked items, people, and relationships as structured records with
  IDs, status, and due dates — not as free text"), §6.5 (write discipline), §6.2 (correct in
  place, never secrets), §6.3, §11.2 (human-readable files reconciled with the store), §12.5,
  §3 step 2. Builds on ADR 0007, 0020, 0021, 0023, 0029, 0030.

## Context

People lived as free-text memories (`kind = person`, the name in `about`): no birthday as a date,
no way to say "Priya is Sam's sister", nothing tied a reminder to someone, and tracked items
("Sam has my blue jacket", "waiting for the refund") had nowhere to go but a goal.

## Decision

1. **A person is a record** (`people`, `person_aliases`, `person_facts`; migration 0017): a
   number, a name, other names ("Mom", "Pri"), and facts of seven kinds: `relation` (to the
   user), `birthday` (month, day, year if known), `likes`, `food`, `contact`, `other`, and `tie`
   (to another person: "Priya is Sam's sister" is Priya's fact, other = Sam, text "sister").
2. **Evidence for every fact** (§6.5): `said_by` (user / inferred), when it was learned, the chat
   and run (`turn_id`, "People.md" for hand edits), and `happened_on` for events.
3. **Corrections in place, never two truths.** A correction names the fact it `replaces`; the
   old one is kept as replaced and never used. One relation and one birthday at a time (a new one
   replaces the old by itself), one tie per pair — partial unique indexes hold it in Postgres. The
   same fact twice is kept once. Names and other names are unique across people (casefold): a
   second "Sam" is refused with who the first one is, so facts never land on the wrong person.
4. **Never secrets:** every name, fact and line passes `enzo.memory.guard`.
5. **Tools** (no approval: local records, each a visible step): `note_person` (add or update:
   name, relation, other names, birthday, facts, ties), `find_people`, `forget_person` (a fact,
   an other name, or the person), `remind_birthday`, `track_item` (new or change), 
   `close_tracked_item`, `list_tracked_items`. `remind`, `schedule_task` and `create_goal` take
   `people` (numbers): links (`person_links`) written in the same transaction.
6. **Recall** (§3 step 2, ADR 0007): before each message, People.md edits are read, then the
   people the message names — by name, first name, other name (any case; names that are
   everyday words like "Will" only with their capital), by relation ("my mom" → relation mother,
   with synonyms), then by meaning (ADR 0030, recall bars) — at most 3, each with up to 12 facts,
   numbers and sources, ties both ways and links. They take at most half of
   `[context] recall_tokens`; memories and past chats fit in the rest. Labelled private.
7. **Birthdays:** `remind_birthday` sets a `yearly` reminder (new repeat; 29 February falls on the
   28th in other years), on the day or N days before, linked with `days_before`. A corrected
   birthday moves it (same id, same time); forgetting the person cancels it. Reminders need no
   approval, so neither does this.
8. **Tracked items** (`tracked_items`, `tracked_events`): title, kind (lent, borrowed,
   owed_to_me, i_owe, waiting_for, other), person, status, due date, folder, what remains. The
   goals' rules apply in the store (`checked_evidence`): closed only on the user's word, a
   verified result with a source, or a passed due date; a plan ("he'll bring it Friday") is
   refused as evidence. Open items (up to 10, soonest first) ride with every message so Enzo
   closes them unasked.
9. **People.md is two-way, like Memory.md (ADR 0023):** `## Name (#id)` headings, `Also called:`,
   `- Label: value _(source; #n)_` lines. Changed line = correction, added = new fact, removed =
   forgotten, new heading = new person, whole section removed = person forgotten (birthday
   reminders stop), renamed heading = rename. Same safety rules: secrets refused and noted,
   unreadable lines kept under "Not saved", no copy stamp → nothing removed, deleted file
   rewritten, non-UTF-8 set aside, three-way merge against chat changes. Plus: a lost heading
   never moves its facts to the person above, and a "tie" to no one known ("Head of: marketing")
   is kept as a note. File tools refuse People.md by any spelling or link.
10. **Privacy (ADR 0029):** names and other names of people (with their relation) are private
    details in every outbound check — messages, form fields and search queries; facts quoted
    word for word are flagged as "something Enzo knows about someone in your life". The prompt
    says never to pass them on unless the user asks.
11. **Search by meaning:** `person` and `tracked` chunks (migration 0017), re-read from the record
    on every hit (a corrected fact never comes back); `search_past_chats` covers them.
12. **Terminal:** `/people` (everyone), `/people <name|number>` (every fact with its source, ties,
    links, tracked), `/tracked [done]`. Endpoints `GET /people`, `/people/{id}`, `/tracked`.
13. **Logs:** `people.saved`, `people.forgotten`, `people.recalled`, `people.file_edits`,
    `tracked.*`, `reminder.moved` with numbers only.

## Not now / limits

- Old `person` memories stay in Memory.md; the prompt sends new facts about people to the people
  records (no automatic migration of free text).
- Tracked items have no file of their own (they are in `/tracked` and on each person).
- Words, not meaning, for the outbound check: a fact said in other words is not flagged; short
  facts (under 4 words) are only caught through the person's name or a topic pattern.
- The web app shows no people yet (the web app comes last).
