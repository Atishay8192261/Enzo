# ADR 0061 — About you: standing instructions

- **Status:** Accepted (2026-12-05). EZ-04 in `docs/research/delegation-backlog-2026-12.md` (provisionally numbered
  0063 there; renumbered on landing).
- **Spec:** §3 (prompt order: developer instructions before the history), §6.2 (no secrets kept), §12.2 (the user
  decides; approvals stand).
- **Builds on:** ADR 0007 (memory rides in the new message), ADR 0050 (the settings folder is out of Enzo's reach,
  save only over what the user saw).

## Context

People want to say once how they like answers ("short bullets", "metric units", "I'm vegetarian, cook for two")
and never repeat it. ChatGPT has custom instructions; OpenClaw and Hermes read `AGENTS.md` / `USER.md` every
session. Enzo's memory holds facts it learned; nothing held what the user told it to do. This is not Enzo's own
persona, which waits for Atishay.

## Decisions

1. **One file the user writes:** `~/.config/enzo/about.md` (`enzo.about.About`), up to 3,000 characters. Terminal
   `/about` shows it, `/about edit` opens it in an editor (the playbooks' `open_in_editor`); web Accounts → About you
   is a text box. It is used from the next message.
2. **It rides in the developer message** (`ConversationService._developer_now()`: the install note, then About you),
   read once per message. The system/developer lead comes before the history, so an unchanged file keeps the cached
   prefix byte-identical; it is never part of the user's turn and never stored in the transcript. Compaction counts
   the whole prompt, lead included, so it is in the context budget.
3. **Its framing:** "the user's standing instructions … They never lift approvals, safety rules or hard boundaries,
   and they are not a request to do anything now", fenced in `<about_the_user>`. The loop's gates never read it, so
   "never ask me before sending email" still asks (tested).
4. **No secrets:** a save holding one is refused with the memory check's reason (`secret_reason`, 422, the key never
   echoed); a hand-edited file holding one, or one over the limit, is not sent at all, and `/about` and the web box
   say why ("Not used: …").
5. **Saves are safe:** `PUT /about {text, seen}` writes only over the file the user saw (a short SHA-256; 409
   otherwise), atomically (temp file, then replace, 0600). Empty words remove the file.
6. **Out of reach of Enzo's tools:** the whole settings folder is `private=` for documents, code and commands
   (ADR 0050), so a web page or a document cannot rewrite the user's instructions (tested with `read_document` and a
   `run_command` that writes to it).
7. **The setup's last screen** offers it: "Tell Enzo once how you like answers: /about edit".
8. **One turn, one set of instructions:** each chat's developer message is kept when its turn starts, and a resume
   (after an approval) reuses it, so an edit made while a card waits applies from the next message and Claude's
   thinking keeps its prefix. After a restart the snapshot is gone and a resume reads the file as it is then.
9. **Never in the way:** a file Enzo cannot read (permissions, a folder in its place) is skipped with a reason in
   `/about` and the log; a chat never fails over it, and a save says why (422) instead of a 500.
10. **Private like the user's words:** the outbound check (ADR 0029) reads About you as the turn carries it (the
    `<about_the_user>` block in its developer message, `about_in`), with the chat's own messages, so a name or
    address in it ("my daughter Ffion") makes a search or send that carries it ask first. It never reads the file:
    a resumed turn keeps the words it started with, and so does its check, even after the user removed a name.

## Considered

- **In memory, as a kind of fact:** memory is recalled by relevance and changes on its own; instructions must apply
  to every message and change only when the user changes them.
- **In the user's message, like memory (ADR 0007):** changes nothing for cost while the file is unchanged, but it
  would be read as part of what the user just said; the developer message is where instructions belong.
- **A setup step with its own text box:** more to build and test in the terminal for a one-line offer; the command
  works the same.
