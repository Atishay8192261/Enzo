# ADR 0081 — Persona: Enzo's character, its face and its name

- **Status** — Accepted (Atishay, 2026-12-16: "Build as written"). His choices, 2026-12-16: voice and face together; a warm,
  direct friend by default; presets plus the user's own words; the user may rename Enzo.
- **Spec** — §0 (identity: product name Enzo, developer Atishay Jain), §3 (prompt order), §10 (clients),
  §12.2 (the user decides; approvals stand).
- **Builds on** — ADR 0061 (About you: a settings file in the developer message), ADR 0050 (the
  settings folder is out of Enzo's reach), ADR 0067 (Look panel), #87 (a face that shows state).

## Context

The system prompt says how to answer (lead with the answer, short bullets) but gives Enzo no
character, so each brain sounds like itself: Claude one way, GPT another. Muse-style agents feel
like one someone. #87 asked for a small face in the status bar that shows what the agent is doing
(thinking, acting, waiting for you), so it feels alive and a waiting card is noticed. ADR 0061
left "Enzo's own persona" to Atishay. About you is the user's instructions. The persona is Enzo's
own character, and the two stay separate.

## Decisions

1. **Four presets and the user's own words.** `friend` (the default), `aide`, `playful`, `plain`,
   or `own`:
   - **friend:** warm, casual and direct. Gets to the point, uses light humour now and then, and
     says so honestly when the user is wrong or a plan has a hole. A capable friend, not a butler.
   - **aide:** calm and polished, like a chief of staff. Little humour, tidy answers.
   - **playful:** more wit and personality, but never at the cost of the answer.
   - **plain:** no character note at all. Only the system prompt's answering rules apply.
   - **own:** the user's words in `~/.config/enzo/persona.md`, up to 2,000 characters.

   Each preset is a short paragraph in `enzo.persona` (`PRESETS`). Its tests pin the shape, not the
   wording.
2. **A name the user picks.** The default is "Enzo". A name is 1 to 24 characters: letters (any
   script, with their combining marks, so रेखा works), digits, spaces, `-`, `'` and `.`. It is
   normalized to NFC first, so a name typed with a separate accent is the same name. It has no
   line breaks, so it cannot carry an instruction into the prompt. The brain is told that its name is the chosen one and that it
   runs on Enzo, built by Atishay Jain, so "what are you?" stays honest (spec §0). The system
   prompt's identity line allows a name the user gave, so the two never conflict.

   The name appears where Enzo speaks as itself: its replies, the face's label, the web top bar
   and the terminal header. Product signs keep "Enzo", because there the system speaks:
   "Enzo is using your computer", "Connecting to Enzo…", "Enzo checks what goes out", setup and
   docs. Calling the assistant Jarvis does not rename the program the user installed.
3. **Where it rides.** The persona note goes in the developer message, before About you
   (`ConversationService._developer_now()`: the install note, the persona, then About you). It is
   read once per message, and a resumed turn reuses its snapshot (ADR 0061 #8). An unchanged
   choice keeps the cached prefix byte-identical; changing it costs one cache write, like editing
   About you. About you comes after it and wins on style: "be formal" in About you beats `playful`.
   The note says so. It also says the persona never lifts approvals, safety rules or hard
   boundaries.
4. **Settings and files.**
   - `~/.config/enzo/persona.json` holds `{"name", "preset"}`. A missing or unreadable file means
     Enzo with `friend`, and never a failed turn. A bad name or preset in a hand edit is ignored
     with a reason, which `/persona` and the web panel show.
   - `persona.md` holds the user's own words. It is checked like About you (ADR 0061 #4, #5, #9): no
     secrets, a length limit, saves only over what the user saw (409), written atomically with mode
     0600. A problem is shown as "Not used: …", and the `friend` note is sent instead.
   - Both files live in the settings folder, so Enzo's own file, document and command tools cannot
     rewrite them (ADR 0050), and a web page cannot give Enzo a new character.
   - Both go in `enzo backup` (`CONFIG_PARTS`).
5. **Privacy.** The user's own words in `persona.md` count as theirs to the outbound check, like
   About you (ADR 0061 #10). A name they wrote there ("talk like my grandad Ivor") makes a search
   that carries it ask first. Presets and the name are Enzo's, not private details.
6. **Not every brain call.** The persona applies to chat replies: chats, scheduled agent tasks
   (ADR 0022) and `enzo ask` (ADR 0075), since all three run as chat turns
   (`ConversationService`). The daily brief is put together in code (ADR 0053), so it has no voice
   to change. Helpers report to Enzo and not to the user, and compaction summaries are not
   replies, so neither carries it.
7. **The face.** It has five moods, worked out in `@enzo/chat` (`mood(state)`) from the chat state
   both clients already keep. The first that applies wins:
   - **away:** offline.
   - **waiting:** an approval card is open.
   - **acting:** a step is running.
   - **thinking:** a reply is streaming.
   - **idle:** none of the above.

   On the web it is a small SVG face (two eyes and a mouth in the accent colour) in the top bar:
   before the chat's title on a wide window, and after the logo and name on a narrow one (the glass
   logo stays, ADR 0067). The rail's heading and the front page's greeting ("I'm Jarvis, your
   personal agent") use the name too. Its label is "Enzo is thinking" (with the user's name for it). It blinks only
   when idle and pulses once on waiting, and it keeps still under `prefers-reduced-motion`. In the
   terminal it is a five-cell glyph at the start of the header, in the mood's colour, followed by
   the mood word when not idle:
   - idle `(•‿•)`
   - thinking `(·_·)`
   - acting `(•ᴗ•)`
   - waiting `(°o°)`
   - away `(-_-)`

   The face is the same for every preset. Character is in the words, and state is in the face.
8. **Commands and panels.**
   - **Terminal:** `/persona` shows the name, the preset with its one-line description, and the
     face. `/persona friend|aide|playful|plain|own` picks one. `/persona name Jarvis` renames, and
     `/persona name` with no name goes back to Enzo. `/persona edit` opens `persona.md` in an
     editor. Picking `own` while the file is empty says "Write it first: /persona edit".
   - **Web:** the Look panel gets a Persona section. It has the name field, the five choices with
     their descriptions, and a text box for the user's own words, shown when `own` is picked.
   - **Gateway:**
     - `GET /persona` returns the name, the preset, the list of presets, the user's own words with
       `seen`, `problem` and `limit`, and the file location.
     - `PUT /persona {name?, preset?}` saves a new name, a new preset or both; a field left out
       stays. So a rename never picks the character again, and a pick never renames. Picking
       `own` always needs usable words; a rename keeps `own` while they are cleared.
     - `PUT /persona/words {text, seen}` saves the user's own words.
     - `POST /persona/open` opens the file in an editor.
     - A bad name or preset gets a 422 with a reason.
   - Changes apply from the next message.

## Considered

- **Putting the persona in the system prompt.** The system prompt is shared and fixed. A rename
  would change the cache's first bytes for every chat, and the user's own words would then sit
  above the safety rules. The developer message is where the user's settings already go.
- **The persona inside About you.** The two do different jobs: one says who the user is and how
  they like answers, the other is who Enzo is. Separate files let the presets exist without
  touching the user's notes.
- **A face per preset.** That is more art to draw and test for little gain, and one face keeps the
  mood easy to read at a glance.
- **Renaming every product string.** "Jarvis is using your computer" would hide which program
  holds the mouse. The signs that guard the user's trust name the software.

## Verification

- Server: each preset, the user's own words, the name and `plain` produce the expected developer
  message (`plain` adds no note). About you follows the persona. A bad file never fails a turn.
  Saves refuse a secret, a stale `seen` and a bad name. A resumed turn keeps its persona. The
  outbound check reads the user's own words. Backup includes both files. Tests fail first, and
  mutants are killed.
- Clients: `mood()` tests cover each state and the precedence order. `/persona` tests cover each
  form of the command. Web tests cover the Look panel's Persona section and the face's label and
  class per mood. Screenshots show the face in the web top bar and the terminal header.
- Live: a chat with the real gateway and a scripted brain shows the persona note and name in the
  request sent to the brain.
