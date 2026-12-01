# ADR 0047 — Library documents in search by meaning, and PowerPoint decks

- **Status:** Accepted (2026-12-01).
- **Spec:** §6.3 ("Past conversations, notes, and documents are chunked, embedded … Verify
  retrieved text against its source"), §7.2.2 Documents ("Docs, decks, sheets, web pages"),
  §10.2 (Library), §12.4 (outside content is data). Builds on ADR 0030 (search by meaning), 0036
  (people chunks), 0038 (files go with the reply), 0042 (Library, reading documents), 0044 (Word
  and PDF made from blocks, edited by number).

## Context

Search by meaning covered memories, goals, people, tracked items, past chats and stored texts,
but not the documents the user keeps in the Library: a dropped lease or a report Enzo made was
found only by its exact words. And of "docs, decks, sheets, web pages" only decks were missing:
Enzo could neither make nor read a .pptx.

`python-pptx` 1.0.2 (PyPI, read 2026-12-01; latest release, Aug 2024; pure Python over lxml,
already a dependency; typed, `py.typed`) is the standard library for .pptx. It pulls
XlsxWriter (for charts), also pure Python. No other maintained pure-Python writer exists.

## Decisions

### Library documents in search by meaning

1. **One more chunk source, `library`** (migration 0022): `chunks.library_id` references
   `library_items` (cascade). An item's text (as the Library already reads it: PDF, Word,
   PowerPoint, CSV, HTML, Markdown and text; now up to 160K characters, the same 200 pieces as a
   stored text) is cut into 800-character windows. Chunks are **untrusted** (outside content):
   they are searched only when the brain searches, and come back fenced.
2. **Re-read when the file changes.** Each item remembers the file its text was read from:
   SHA-256 of its bytes and its size + modification time (`file_digest`, `file_stamp`). Every
   indexing pass (on each wake and each minute) stats each item's file; a new stamp is checked
   against the hash, and only changed bytes are read again (`Library.refresh`). An item whose
   text is newer than its chunks (`indexed_at < updated_at`) is cut again; unchanged pieces
   keep their vectors. A missing file is left as it is (hidden from the list until it is back).
3. **Removed means gone.** A removed item is left out of every search at once (SQL), and its
   chunks are deleted on the next pass.
4. **Checked against the source** (§6.3 step 5, `Library.check`): before use, a hit's item must
   still be in the Library, its file must still be the bytes its text was read from (stamp, or
   hash when the stamp moved), and the kept text must still hold the hit's words at that place.
   A file saved again outside Enzo fails the check until the index has read it again, so stale
   words are never quoted. The hit carries the item's title, path and place (`Hit.shelf`).
5. **Library search is hybrid** (`Library.search`, `GET /library?q=`): items holding every word
   (Postgres full text, as before, now ranked) fused by reciprocal rank (k = 60) with items whose
   chunks are about the query by meaning (at the chat recall floor: a list should not fill up
   with loosely related files). `LibraryOut.by_meaning` says how it searched; with meaning off
   the web panel and `/library` say "searched by words only".
6. **The brain's search** (`search_past_chats`) includes Library documents: `kind` document,
   deck, sheet or web page; `where` = `Library: “Title” (~/Enzo/Documents/lease.pdf)`; `document`
   = the path to read in full with `read_document`. Results stay fenced as data.
7. **Recall names, never quotes.** Before each message, up to two Library documents about it (by
   meaning only, recall floors) ride as names and places, never their words ("Documents in the
   user's Library that may be about this message … read it or search it"): ADR 0030 keeps outside
   content out of unasked recall, and this keeps it so while letting the brain know to look.
8. **Dropped documents join the Library** (`POST /documents`, as "kept by you"), so what the
   user hands Enzo is found later by its words and meaning.
9. **Embeddings off** (`ENZO_EMBEDDINGS=off`, Intel Macs, no pgvector): chunks are still made
   (word search uses them), nothing is embedded, recall names no documents, and the apps say the
   Library was searched by words only.

### Decks

10. **Made from slides, never a file format** (`enzo.documents.deck`): an optional title slide
    (title, subtitle), then slides with a title and bullets or a paragraph, an image from the
    image store (beside the text, or filling the slide), a simple table (≤ 10 columns, ≤ 30
    rows, ≤ 300 cells, on a slide of its own), speaker notes, or a section divider. Inline marks
    as in documents (bold, italic, code, http(s)/mailto links). Limits: 200 slides, 20 bullets a
    slide, 50 images. Slides that cannot be laid out are refused with the reason.
11. **PowerPoint's own layouts** (Title Slide, Title and Content, Section Header, Title Only) from
    python-pptx's template, so the deck restyles in one go in PowerPoint, Keynote or Google
    Slides. 16:9 by default (4:3 on request): the masters and layouts are widened too (every
    place read before any is changed), so a slide added later lays out the same. Body text is
    sized by how much there is (28 to 14 pt; python-pptx cannot measure text without the fonts)
    and marked shrink-to-fit. Empty placeholders are removed (no "Click to add title"). No
    author, "python-pptx" comment or old dates in the file.
12. **Numbered as PowerPoint numbers them**: with a title slide, it is slide 1, so "change slide
    3" means what the user sees. `edit_deck` replaces, inserts or deletes slides by number
    (numbers before any change), or changes the title/subtitle; the title slide itself is
    changed only through those. Same safety as ADR 0044: content + SHA-256 in
    `.enzo/documents/<path>.json` (0600), the previous file in `.enzo/history`, and a deck changed
    outside Enzo or not made by it is never rewritten.
13. **Tools** in the "documents" toolbox (now 10): `create_deck`, `edit_deck`; `document_outline`
    lists a deck's numbered slides; `read_document` reads any .pptx (`[slide n]`, title, text top
    to bottom, tables as rows, groups, speaker notes; the zip-bomb check shared with Word). Decks
    are delivered with the reply and so join the Library, where their text is searched like any
    document. Dropping a .pptx into a chat works like a PDF.

## Not done

- Charts, nested bullets, slide themes beyond the built-in template, and editing a deck Enzo did
  not make.
- Library search by meaning is English-only, like the rest (the model and the word search).
- A scanned PDF has no text, so it is found by its title and name only.
