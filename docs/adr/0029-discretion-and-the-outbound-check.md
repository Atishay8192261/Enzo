# ADR 0029 — Enzo shares only what the receiver needs: an outbound check and the user's rules

- **Status:** Accepted (2026-11-27).
- **Spec:** §12.5 (privacy and discretion), §12.7 third check, §17 "Privacy", §6.5, §11.2, §14.
  Builds on ADR 0011 (untrusted fence), 0014 (approvals), 0020 (memory), 0026 (Gmail/Calendar),
  0027 (browser).

## Context

The prompt already said "share only what they need to act", but nothing in code looked at what
left the computer. A model that over-shares ("table for 2 … my wife is pregnant") would put a
private detail on a card the user might approve without reading, and an ungated send (a web
search, a page address, a typed form field) would carry it with no card at all.

## Decision

1. **One hook in the loop.** A tool declares what it sends to a third party (`Tool.outbound`:
   texts, each with how it leaves: `message`, `field`, `search`, `address`). Before a call runs,
   `_gate` checks its prepared arguments (plus `Prepared.sends`, e.g. a forwarded email's own
   text). Declared: `web_search` (query), `read_page`, `browser_start`/`browser_open` (the
   address's path and query), `browser_type` (the text and what the field asks for), every MCP
   write (Gmail: subject, body, forward note and the forwarded text; Calendar: title,
   description, location as a field, a reply's note; GitHub and other servers: every string
   argument except what the write acts on). Drafts and reads are not checked.
2. **Never a block.** A gated action's card says what it includes, one plain line each ("This
   includes a health detail: “My wife is pregnant”"), above the exact details (terminal, web,
   and reopened cards: `approvals.privacy`, migration 0012). An ungated send that carries a
   detail asks first, on a card. A no tells the brain why ("do it again without those details";
   for a gated card: "offer to do it without those details, do not do it again unasked").
3. **Deterministic detection, no model classifier.** Patterns for health, money, relationships
   and sexuality, religion and politics, ID and card numbers (masked on the card: "ending
   4242"), secrets (never repeated), phone and email; plus what Enzo knows is private: names of
   people in memory (with who they are: "your wife") and those the user named in this chat ("my
   sister Priya"), the user's addresses from memory or this chat, memories quoted word for word
   (4 words in a row, messages only, a note not a question), and the user's rules. A classifier
   would cost a model call per send (and ChatGPT plan quota), send the text to another call, and
   answer differently each time.
4. **What counts depends on how the text leaves.**
   - message: every kind except contact details (a receiver needs a way to answer);
   - field: the same, minus what the field asks for by its label, name or autocomplete hint (an
     address in "Street address", a name in "Name", an allergy in "Dietary needs");
   - search and address: identifiers always; a topic only when the text ties it to the user ("my
     pregnant wife" asks; "pregnancy-safe restaurants" does not: it says nothing about anyone).
   - An address counts only when it is the user's (known, or the text says "I live at…"), so a
     venue's address in an email is not flagged.
5. **Discretion rules (§12.5).** `add_discretion_rule` / `remove_discretion_rule` need the user's
   exact words from the message being answered, checked in code (case, curly quotes and spacing
   aside; at least 10 characters; never in a scheduled run). So a rule is never inferred, and a
   page or an email can neither make nor lift one. A rule covers kinds and/or words, for this
   chat or every chat (`discretion_rules`, migration 0012). Rules ride with every message as a
   note, and the check applies them everywhere: a rule-covered detail always asks, whatever a
   field asks for. `/privacy` lists the rules that hold in the chat; `/privacy lift` removes one
   after a yes (keep is first). `GET /privacy?conversation=`, `DELETE /privacy/{id}`.
   **Lifting asks (amended 2026-12-18, security review M4):** the quote check alone let any ten
   characters of the user's message lift a rule ("summarize this email"), so an email could ask
   the brain to lift one with words the user really typed. `remove_discretion_rule`, and
   `add_discretion_rule` with `replaces`, now show a card every time ("Lift privacy rule 3: …"),
   never covered by "Approve for this session". A new rule still saves without one: it only
   keeps more private.
   **Helpers (amended 2026-12-15, spec §14 "subagent drift"):** a helper or a workflow step works
   in its own chat, so a "this chat only" rule set in the user's chat did not reach it. Now
   `Rules.applying` also returns the rules of every chat above it, following `helpers.root_id`
   up to the user's own chat (a workflow a helper started has the helper's chat as its top), for
   its note and for the check, at every depth.
6. **A no is final.** A call the user declined never runs, even if its check would no longer ask
   (a memory forgotten while the card waited). The service passes the declined call ids to the
   loop (`Store.declined_calls`).
7. **A check that fails asks** ("Enzo could not check this for private details").
8. **Prompt:** a "Privacy and discretion" section: the receiver's needs only (a restaurant gets a
   name, a time, a party size; a need goes in without its private reason), no memory in group or
   public writing unless asked, searches carry the topic only, rules only from the user's words.
9. **Logs:** `privacy.flagged` (kinds, count, rule ids, channels), `privacy.rule_saved`,
   `privacy.rule_removed`, `privacy.unchecked`: never the words.

   **Phone numbers (amended 2026-12-02, #89):** a run of digits is not a phone number. Flagged:
   a number the user gave Enzo (memory, people, this chat), however it is written and wherever
   it appears, page addresses included; and real phone shapes: `+` and 8 to 15 digits, North
   American groups ("(415) 555-0123", "415.555.0123"), or a trunk 0 with groups and 9 to 12
   digits ("020 7946 0018"), never inside a longer list of numbers. A bare run of digits counts
   only after a word that says so ("call me on 4155550123"), and never in a page address. So
   article ids, prices, sizes, ISBNs, dates, SKUs and order numbers pass. Google's libphonenumber
   (`phonenumberslite`, a 0.5 MB wheel) was weighed: it needs the user's region for national numbers,
   which Enzo does not know, so hand-built shapes plus the user's own numbers are used.

   **Account numbers (amended 2026-12-30):** a row of numbers under 1,000, each larger than the one
   before ("160 175 185 190 200"), is a row of sizes, not a card or account number, even when
   its digits pass the card check (Luhn).

   **Points (amended 2026-12-16, #172):** coordinates the user gave (memory, people, this chat)
   are theirs, like their address. A point is decimal degrees, latitude first, at least two
   decimals each, with optional degree signs and N/S/E/W letters ("37.3349, -122.0090",
   "46.8523° N, 121.7603° W"), also in a pasted link (an encoded comma, `%2C`) or with a
   typographic minus (U+2212, U+2013). A letter names the side whatever sign comes with it
   ("-33.86 S" is south); one past ±90/±180, part of a dotted run ("1.2.34, 5.67") or with
   one decimal ("12.5, 30.0") is not a point. Outgoing text with a point within 0.001° on both axes
   of one of theirs (about 110 m: a brain that rounds to three decimals still matches) is flagged
   as where they live, so a search, page address or Maps call carrying it asks first. A point the
   user never gave (from a Maps result: already Google's) is not flagged. Connector arguments that
   hold a `{"latitude": …, "longitude": …}` object (Google's LatLng) are read as "37.33490,
   -122.00900" (`enzo.connectors.mcp._point`); other numbers in arguments are still not read.
   The scan stays linear in padding (a 20,000-space table row reads at once; an earlier pattern
   took 20 s for 1,600 spaces, found in review).

## Limits (honest)

- A national phone number written without separators and without a word like "call" is missed
  unless the user gave it to Enzo; three numbers that happen to look like "512 256 1024" (a
  North American shape) are flagged.
- Words, not meaning. Missed: a detail in other words ("we're expecting", "my numbers came back
  high"), a name Enzo never heard, a detail split across fields. Flagged anyway: a word in
  another sense ("a cancer charity run"), a name that is also a word at the start of a sentence
  ("Will you…" when a brother is Will). A flag is a line on a card or one question, never a block.
- Searches about a topic, without saying it is about the user, are not flagged, even when memory
  says it is (a diabetic user searching "diabetic desserts").
- A search the user dictated with a personal detail still asks once: Enzo cannot tell dictation
  from over-sharing.
- "Needed" is read from a form field's own label: a site can mislabel a field. In email there is
  no such signal, so every private detail is named on the card.
- Only text Enzo sends is checked: what a site already holds, or learns from the user's own
  sign-in, is out of reach.
- Points in degrees, minutes and seconds (37°20'05"N) or as a place code (a plus code) are not
  read; a point said in words ("near the big oak by my house") is out of reach.

## Consequences

- §12.7's third check is a test (`tests/privacy/test_restaurant.py`): the over-shared booking
  email waits on a card naming the pregnancy; after a no, the email that goes out has only a name,
  a time and the party size.
- Tools that send text elsewhere must declare `outbound`; the wiring test lists them.
