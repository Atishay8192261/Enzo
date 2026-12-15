# ADR 0038 — Files go with the reply that made them

- **Status:** Accepted (2026-11-30).
- **Spec:** §3 step 7 ("a file that is ready must be delivered as an attachment in that same
  message, not announced as 'ready, go find it'"), §10.3 ("files are delivered, not announced"),
  §10.4 ("ask for a document and confirm it arrives as an attachment in the reply"), §11.2 (the
  user-visible folder vs the hidden one). Builds on ADR 0011 (workspace), 0006 (`done` event),
  0017 (terminal layout), 0034 (Enzo on another machine).

## Context

Enzo writes documents into `~/Enzo` (`create_file`, `edit_file`), and the system prompt asked it
to "attach" them, but nothing could: a reply only said where the file was. On the web there was
no way to get the file at all, and with `enzo deploy` the file is on another machine.

## Decision

1. **A tool that writes a file says which one:** `Tool.delivers(params) -> path` (`create_file`
   and `edit_file`). `ToolRegistry.delivered(call)` validates the call first and never raises.
2. **Which files go with a turn comes from the transcript** (`enzo.agent.delivery.Delivery`):
   every call in the turn (from its user message on) whose tool delivers a file and whose result
   is not an error, in the order first made, once each, and only if the file still exists at the
   end (a file deleted later in the turn is not offered). Nothing new is stored, so a reopened
   chat shows exactly what the live reply showed, and no migration is needed.
3. **Live:** the `done` event carries `files` (path inside the folder, name, `~/Enzo/…` location,
   bytes, media type). A turn that stops for an approval is not over: its `done` carries none,
   and the files arrive once, with the reply that ends the turn.
4. **Reopened chats:** `GET /conversations/{id}/messages` puts `files` on each turn's last
   assistant message with words (or its last assistant message when it has none).
5. **Saving:** `GET /files/{path}` (behind the token) serves a file from the Enzo folder only:
   the same resolver as the file tools refuses `..`, absolute paths, links that lead out, the
   hidden `.enzo` folder and folders. It is always an attachment, with `nosniff`,
   `Content-Security-Policy: sandbox` and `no-store`: a page Enzo wrote is saved, never opened as
   part of the gateway's own site, where its scripts could reach the user's chats.
6. **Apps:** web shows a card per file under the reply (name, size, location); a click downloads
   it through the gateway with the token, so it works when Enzo runs elsewhere (`enzo deploy`); a
   failure says so in plain words. The terminal shows `▤ name · size` and the location on its own
   line under the reply (a long path wraps whole, ready to copy or click). Both read the same
   `ChatItem.files` from `@enzo/chat`.
7. **The prompt** tells the brain the file is attached for it: make the file before saying it is
   ready, and never ask the user to go and find it.
8. **Files a command makes** (added 2026-12-15). A command's files do not follow from its
   arguments the way a file tool's do, so `run_command` reads the Enzo folder
   before and after (modified time and size of each file) and its result starts with `made`:
   the files new or changed that the command names. `Tool.reports_made` tells `Delivery` to
   read that list.
   - Only a file the command names (its path in the Enzo folder or its own name, standing
     alone: `n.csv` is not named by `n.csv.bak`; a backslash escape such as `sales\ report.csv`
     counts) is the command's own. The folder is read
     whole, so without this a note the user saved meanwhile, or a file Enzo wrote for another
     chat, would go with this reply and into the Library under this chat. No portable way to
     see which process wrote a file exists (it would need fanotify or fs_usage, both root), so
     the tool's description asks the brain to name what a command makes
     (`python chart.py chart.png`). A file it does not name is not attached.
   - A name that is not UTF-8 on disk is left out: the result is JSON and could not hold it.
   - Never hidden files or folders, `__pycache__` or `node_modules`. Up to 20,000 files are
     read; past that, nothing is reported rather than a wrong list.
   - More than 10 changed files is a batch (an unzip, a build), not a file to hand over: none
     are attached, counted before the name check (an unzip that also writes a named summary is
     still a batch), and the reply says where they are.
   - `made` is read only at the very start of the stored result, which Enzo wrote before
     anything the command printed (the printed text is JSON-escaped after it), and it is kept
     whole when a long result is shortened (`WHOLE_FIELDS`). A command cannot name a file to
     attach by printing something.
   - Commands in a code project are not covered: those files are in the project, which the
     apps do not serve.

## Not done

- Terminal against a deployed Enzo: the location is on the other machine; saving a copy locally
  (`/save`) can follow if Atishay wants it.
- Files from other tools (browser downloads, screenshots) are not delivered: they live in Enzo's
  private stores, not the user's folder. A tool that writes to the folder only needs `delivers`.
- A library view of every file Enzo made (§10.2) is not built; the Enzo folder itself is it.
