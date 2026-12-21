# ADR 0050 — The user's own playbooks

- **Status:** Accepted (2026-12-03).
- **Decision by Atishay (2026-12-03):** playbooks are the user's own from day 1. Enzo learns from repeated asks and
  routines and suggests playbooks and edits to existing ones; nothing is saved or changed without an approval card.
  Users view and edit them (`/playbooks`, plain files) in `~/.config/enzo/skills`, out of reach of Enzo's file tools
  and web pages. Every install starts clean.
- **Spec:** §7.2.3 (a skill is the procedure for a task, with its checks). Builds on ADR 0039 (format) and 0040
  (toolboxes).

## Decision

1. **Where.** `Settings.config_dir / "skills"` (`~/.config/enzo/skills`), plain Markdown in ADR 0039's format
   (`title:` / `when:` / `---` / `## Steps` / `## Check before saying it is done` / `## Present`). The folder does not
   exist until the first save (every install starts clean). A user file overrides the built-in playbook of the same
   name; built-ins stay as read-only defaults in the package. A user file that does not load is listed with why, and
   the built-in of that name (if any) is followed instead (`enzo.skills.user.Playbooks`).
2. **Live.** Before each new message (`ConversationService.add_message_notes`) the folder is listed; when a file was
   added, edited or deleted by hand, `use_skill` is rebuilt (its enum and its list of playbooks) and swapped into the
   registry in place (`ToolRegistry.swap`), so the user's hand edits count from their next message.
3. **Saving only through a card.** `save_playbook` (toolbox "playbooks") always asks: the card shows the exact file as
   a diff against the current one (all `+` lines for a new playbook), the summary says new / change / own version of a
   built-in, and it has no session rule ("always asks: it changes your playbooks", ADR 0049). The call is pinned to
   the user's file as shown (a hash): edited by hand while the card waits, it asks again; the handler refuses a stale
   pin too. A file that would not load is refused before anyone is asked.
4. **Suggestions** (`enzo.skills.learn.Coach`), as notes for the brain on the user's own messages only (never a
   scheduled run, a watch or a helper's brief), nothing saved by them:
   - *Repeated ask:* the user's typed messages of the last 60 days (at most 400), compared by content words (lowercased,
     stop words dropped, and words on how to shape the answer too, such as "one short line" or "bullet points",
     since three "in one short line: say hi" made a web search a routine (2026-12-17); plural/-ing/-ed endings cut): similar when they share at least 2 words and 60% of the shorter
     ask. At the third similar ask, when no playbook's title + "when" line matches it and no `save_playbook` card was
     shown since the first of those asks, the note quotes the earlier asks with their dates and weekdays (so the brain
     can say "you do this every Sunday") and asks it to do the task, then offer a playbook. By words, not meaning: it
     errs towards saying nothing.
   - *Correction:* when the reply before loaded a playbook (`use_skill`), the note names it and asks the brain to offer
     a change if this message corrects how it went.
5. **Out of reach.** File tools are confined to the Enzo folder (links out refused, unchanged). `read_document`
   refuses anything in Enzo's settings folder (`private=`), even with a yes. `run_command` and `run_in_project` refuse
   a command whose text names that folder (its path, `~/.config/enzo`, `$HOME/.config/enzo`, any `.config/enzo`,
   `XDG_CONFIG_HOME`) before anyone is asked. Web pages: `read_page` and the browser take only http(s) (no `file:`),
   and `GET /files` serves only the Enzo folder. Page text can at most get the brain to call `save_playbook`, which
   shows the user the exact file first.
6. **Apps.** `GET /playbooks`, `GET /playbooks/{name}`, `POST /playbooks/{name}/open` (makes the user's own copy of a
   built-in first, then opens it with `open -t` on macOS or `xdg-open`; `ENZO_NO_EDITOR` turns that off),
   `DELETE /playbooks/{name}` (the user's file only; with `?seen=`, only if it is still the file shown, as the web app
   sends it). Terminal: `/playbooks`, `/playbooks show|edit|delete <name>`
   (delete asks, keeping it is the first choice). `PUT /playbooks/{name}` saves the user's own edit from the web app:
   `{text, seen}`, where `seen` is the file's hash from `GET /playbooks/{name}` (null: no file yet). `seen` hashes the very bytes shown (never a path a listed file did not come from). The check
   runs once the new words are written beside the file, right before they replace it. A file that changed
   since is refused (409, the editor keeps the words), a file that would not load is refused (422, with the reason), and
   only JSON bodies are taken (a web page cannot post it as a simple form). Web: Accounts → Playbooks lists yours and
   the built-in ones, shows a file, edits it (a built-in one as your own copy) and deletes yours after a yes. This is the
   user's own hand, like their editor; Enzo itself still changes a playbook only through the diff card.

## Consequences

- A command's text is all the guard sees: a script that computes the path can still reach the folder; the user sees
  every command's exact text first (ADR 0039).
- Evals and `enzo verify` use only the built-in playbooks (`core_tools`), so a user's files never change them.
