# ADR 0076 — `@` file references in the input

- **Status** — Accepted.
- **Spec** — §10.1–10.2, §7.2.2. Backlog EZ-08.

Naming a file by typing is faster and more exact than describing it. In both apps, typing `@`
at the start of a word lists matching files. Tab or Enter replaces the typed word with
`@<path> `. When the message is sent, each chosen file that the text still names is added in one
`Attached: a, b` line at the end. Documents dropped into the web app use the same line
(ADR 0042), so Enzo reads both kinds with its normal tools and their rules: the code tools read a
granted project, and `read_document` asks first outside the Enzo folder.

1. **One endpoint: `GET /files?q=`.** It returns up to 20 `{path, where}` rows. `/files/search`
   was rejected because it would hide a real file named `search` from `GET /files/{path}`. `q` is
   at most 200 characters. The endpoint needs the gateway token like every other route.
2. **What is offered.**
   - Files in the Enzo folder, found with `os.walk`. Hidden folders are pruned and links that leave
     the folder are refused by `Workspace.resolve`.
   - Files in granted code projects, found with the project's own `list_files` (ripgrep when
     present). That listing honours `.gitignore` and never lists `.git`.
   - Never a path with a part starting with `.`: this covers `.enzo`, `.git`, `.env` and dotfiles.
   - Never a file `secret_file` flags.
   - Never the settings folder, which lies outside both roots and can never be granted.
   - A project that moved or is no longer a folder offers nothing. Its error is swallowed, so the
     list never fails because of one project.
3. **Order.** Files whose name starts with the typed words come first. Then files whose name
   contains them, then files whose path contains them, then subsequence matches. Recent files come
   first within each group, then by path. Each root offers at most 5,000 files. The files are
   checked in a worker thread that stops at that budget, so a huge project never holds up the
   gateway. The project's ripgrep or git listing runs as a subprocess.
4. **Paths.** An Enzo-folder file is relative (`Documents/plan.docx`), which is how the file tools
   name it. A project file is the project's shown path plus the relative path
   (`~/code/app/src/planner.py`), so Enzo can see which project it belongs to.
5. **Only chosen files are attached.** A typed `@name` that was never picked from the list stays
   text. An email address is never searched, because `@` must start a word. A chosen file the user
   later deleted from the text is dropped. So is one edited into a longer name: `@plan.md.bak` is
   not `@plan.md`, while `@plan.md, please` still names it. The web app keeps the chosen paths in
   each chat's draft. The terminal keeps them beside its one input. Both check them on send
   (`@enzo/chat` `atWord`, `chooseFile`, `referenced`, `withReferences`).
   While a message waits (ADR 0060), each picked occurrence is kept separately from the text.
   Taking the message back restores those occurrences. On send, Enzo adds an `Attached:` line only for references
   still in the edited message and for documents the user dropped into the web app.
6. **Typing stays live.** The list is fetched 120 ms after the typed words stop changing. A result
   for older words is ignored, so a stale list never shows. Before a list arrives, Enter sends the
   text as typed. The terminal reads its options from the input's live text, as
   playbooks do (ADR 0060).
7. **The list is safe to move through.** Up and down arrows move the highlighted file in both apps;
   Tab or Enter takes it. A path whose link leads to a hidden or key file is never offered.

**Not done:** folders, git diffs and URLs after `@` (Hermes has them). Projects are matched by path
words only, not by meaning.
