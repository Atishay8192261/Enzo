# ADR 0069 — Export a chat as Markdown

- **Status:** Accepted (2026-12-07). EZ-03 in `docs/research/delegation-backlog-2026-12.md`.
- **Spec:** §10 (the chat surfaces), §11.3 (nothing secret in what Enzo writes for people), §12.
- **Builds on:** ADR 0038 (files a reply makes), ADR 0042 (Library, cards), ADR 0065 (temporary chats).

## Context

People keep or share a conversation outside the app (Codex CLI and Claude Code have `/export`; Hermes exports
sessions). Enzo's chats live only in its database.

## Decisions

1. **One endpoint makes the file: `POST /conversations/{id}/export {timezone?}`** writes
   `~/Enzo/Exports/<chat title> <date>.md` (a free name: a second export never overwrites the first), keeps it in the
   Library as the user's own (`marked`, with its chat) and returns it like a file a reply made (`FileOut`). The brief
   asked for a `GET` that returns the text; a `POST` that saves the file serves both apps with one path: the
   terminal shows the file line (`▤ name · size`, where it is), the web app downloads it through `GET /files/{path}`
   (an attachment, with the token) and says where it was saved. A temporary chat's export is saved but never kept in
   the Library (ADR 0065). The name is redacted like the text (a key pasted in a first message titles the chat),
   at most 200 bytes of title (room for the date and " (999)" in a 255-byte file name), never a name the Library
   still holds for a file that moved away, and the file is the user's alone (0600).
2. **What the person saw, in order** (`enzo.agent.export.chat_markdown`, a pure function):
   - the title, the time span and when it was exported, in the user's zone;
   - each message under **You** / **Enzo** with its time (a user's message at its turn's start, as the apps show
     it); a reply after steps reads on under the same heading;
   - each step as one line in the apps' words (`Tool.activity`), with " · failed", " · stopped", " · not run";
   - what asked first: "Approved: …", "Declined: …" (a declined step gets no step line: it never ran), "Waiting for
     approval: …", "Approved for this session: …";
   - the user's words as a quote (`> …`): a quote block ends with them, so a code fence pasted without its closing
     fence cannot swallow the replies after it;
   - files a reply made as links relative to `Exports/` (`../<path>`, percent-encoded: `#`, `?`, `%` and spaces are a
     file's characters, not parts of an address);
   - cards as a bold title and a list (time, place, price, the source as its site, a note; the detail under it);
   - pictures as "(1 picture attached)"; runs Enzo started as **Scheduled run**, **Watch**, **Helper's brief**;
     helpers' reports to Enzo (`handoff`) left out.
3. **Never in it:** the context part sent with each message (`[sent …]`), memory and other notes after it (only the
   user's first part is their words), tool arguments and results, replay data. Titles, labels and card fields are
   made one line, so nothing can start a heading or end a link early. The whole text then passes through
   `enzo.redact`: a key typed into the chat by mistake leaves as `[redacted]`. A bearer token is taken from the next
   line only after `Authorization:`; prose that ends a line with "Bearer" keeps its next word and line break.

## Not done

- Pictures themselves (they stay in Enzo's private image store); a whole-chat bundle with its files.
- Exporting several chats at once.

## Verification

- `server/tests/test_export.py`: order of text, step, picture, declined approval, file and card; no context part,
  memory note, tool argument or result, and the key redacted; step outcomes and session approvals; scheduled runs
  named, handoffs left out; a title with new lines stays one heading; a link target cannot break out; through the
  gateway: saved in `Exports/`, downloadable from `/files`, in the Library with its chat, a second export a second
  file, an empty or unknown chat refused, a temporary chat's export not in the Library. 10 mutants, all killed. Review fixes, each
  failing first: a key in the title, a long title in a 3-byte script, `#`/`?` in a file link, an unclosed pasted
  fence (parsed with markdown-it), a moved Library file's name, the file's mode.
- Terminal `Export.test.tsx`, web `Surfaces.test.tsx` (the error, then the download and the banner), SDK test.
- Live: a real gateway and Postgres with a seeded chat (a step, a file, a key); Chromium clicked **Export**: the
  download, `~/Enzo/Exports`, the Library entry and the redacted key were all as above.
