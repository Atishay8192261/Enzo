# ADR 0042 — Library, goals view, cards, citations, other chats and documents

- **Status:** Accepted (2026-12-01).
- **Spec:** §10.2 (Library, Goals view, side chats), §10.3 (cards, citations), §10.4 (chats do not
  leak), §7.2.2 (Chat and Documents tool categories), §11.2 (structured records, the user-visible
  folder), §12.4 (outside content is data). Builds on ADR 0011 (workspace), 0023 (goals), 0038
  (files go with the reply), 0040 (toolboxes).

## Decisions

1. **Library = a list over files in the Enzo folder** (`enzo.library`, table `library_items`,
   migration 0018). Two ways in: every file a reply delivers (ADR 0038) is kept when its turn ends
   (`KeepDelivered`, a turn hook that reads the saved transcript), and the user marks any other
   file (`POST /library`, or asks Enzo: `keep_in_library`). Files stay where they are; a row holds
   title (its own, a Markdown heading, else the name), kind (document, sheet, deck, web page,
   other, by extension), origin, the chat it was made in, and up to 50K characters of its text
   for search (Postgres full text, word starts with `:*`, plus the path). A file moved away outside
   Enzo is left out of the list until it is back. Removing moves the file to `.enzo/trash` and
   marks the row (`removed_at`), so the path can be kept again later. A file the user marked stays
   "marked" when Enzo touches it again.
2. **Routes:** `GET /library?q=&kind=`, `POST /library`, `GET /library/{id}/text` (its text now,
   ≤200K characters, to read in an app), `DELETE /library/{id}`. Saving goes through `GET
   /files/{path}` (always an attachment, ADR 0038). Apps: web **Library** panel (search, kind
   filter, open = read in the panel, save, remove with a confirm); terminal **`/library [words]`**
   (a picker; Enter offers Open / Save a copy / Remove).
3. **Goals view** (web): the open and finished goals with status, due date, steps with their
   evidence, check-ins, why it closed, and the documents in its folder (`GoalOut.documents`, newest
   first, hidden files left out, up to 30), each ready to save.
4. **Cards are made by a tool** (`show_card`, "cards" toolbox): options, list, agenda (each item
   needs `when`), products (each needs `price` and `source`). Items are made printable (no escape
   codes reach a terminal); a source is an http(s) address only, shown as its site. Like files,
   the cards a turn showed are read from its transcript (the tool's own result, kept whole) and go
   with its reply: `done.cards` live, `cards` on the reply in `GET …/messages`. No new storage.
   Web draws cards (an option's "Choose" button fills the composer); the terminal draws a block.
   Three more kinds (Dec 2026, from the reference designs): event (each needs `when`; an optional
   `date`, a real day as YYYY-MM-DD, draws a date tile), trips (flights or trains; each needs
   `depart`, `arrive`, `origin` and `destination`, with optional `duration` and `stops`, and can
   be chosen like an option) and links (each needs `source`; the web draws a tile that opens it).
   The new item fields are left out of a card that doesn't use them, so older cards read the same.
5. **Citations:** search results and pages carry `cite`: `[site/path](exact address)`. The prompt
   says to cite each web fact after its sentence's punctuation. Both apps treat a link whose words
   are its own address's site and path as a citation: drawn small, and punctuation that a model
   put after one is moved before it (`placeCitations` in `@enzo/chat`). "Location" is the page's
   address; a text-fragment link to the exact sentence is left for later. No social-post tools
   exist yet, so "post id" citations have nothing to cite.
6. **Other chats** ("chats" toolbox): `list_chats` and `read_chat` (the user's words and Enzo's
   replies only, newest last, fenced as outside content). They run only in a turn the user's own
   message started (`origin_var`): a scheduled run, a watch, a helper or a report coming back
   cannot read the user's other chats. The current chat and the trash are refused. A test runs
   spec §10.4's first check: the same question in the main and a side chat gets the same memory,
   and neither chat's words reach the other.
7. **Documents** ("documents" toolbox): `read_document` reads PDF (`pypdf` 7.2, pure Python, its
   own decompression limits), Word (`python-docx` 1.2: paragraphs and tables in order, headings as
   `#`) and the text kinds; ≤30 MB; a .docx whose parts unpack past 200 MB is refused before it is
   opened; password-protected and scanned (no text) PDFs are refused in plain words. A file in the
   Enzo folder is read at once; one elsewhere asks first with its exact resolved path, and only
   document extensions are ever read from outside (a key file is refused whatever its name).
   Dropped files: `POST /documents` (raw bytes, name in `x-enzo-file-name`) saves to
   `Documents/<safe name>` (`name (2).pdf` when taken); the apps add an "Attached:" line naming it.
   `create_sheet` writes CSV (cells that look like formulas are written as text: CSV injection);
   `create_web_page` renders Markdown (`markdown-it-py` 4.3, raw HTML off, links only http(s),
   mailto, tel and #) into one HTML file with inline style, light/dark, and a CSP that forbids
   scripts, forms and frames. Both deliver with the reply and so join the Library. Word and PDF
   *output* is built elsewhere (feat/create).

## Why toolboxes, not the core

ADR 0040 keeps new tools out of the core. Cards cost one load per chat; the catalog and the system
prompt name the cards toolbox for choices, products, agendas and checklists.

## Not done

- Decks: listed as a kind; no deck reader or maker (since built: ADR 0047).
- Library search by meaning (it uses words); documents are not added to the semantic index
  (since built: ADR 0047).
- Terminal "open" uses the system opener on the gateway's machine: with `enzo deploy` it opens
  nothing locally (Save a copy works everywhere).
