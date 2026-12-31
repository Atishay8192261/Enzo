# ADR 0044 — Word and PDF documents

- **Status:** Accepted (2026-12-01).
- **Spec:** §7.2.2 Documents ("Create document, edit, share, export"), §3 step 7 and §10.3 (files
  are delivered), §11.2 (the user-visible folder). Builds on ADR 0011 (workspace), 0038 (files go
  with the reply), 0039 (playbooks), 0040 (toolboxes). Atishay's decision of 2026-11-30.

## Context

Enzo could only write text files. People ask for a report to send, a letter to print, a plan as
a PDF. The install is one line and pure Python where possible (no LibreOffice, no Pandoc).

Libraries checked on PyPI (2026-11-30): `python-docx` 1.2.0 (the standard; pure Python over lxml,
already a dependency; typed), `fpdf2` 2.9.0 (pure Python, Oct 2026, Unicode TTF fonts, tables,
links, bookmarks), `reportlab` 5.1.2 (C extension, heavier API), `markdown-it-py` 4.3.0
(CommonMark + tables). `pypdf` 7.2.0 reads PDFs in tests only. Reading PDF/Word input and the
Library belong to the surfaces work, in its own modules.

## Decision

1. **The brain sends structured content, never a file format** (`enzo.documents.blocks`):
   heading (1–3), paragraph, bullets, numbered, table (header + rows), image (an id from the image
   store, ADR 0033, with a caption), quote, code, page break. Text in a block may use inline
   Markdown (bold, italic, code, links); only http(s)/mailto links are kept, raw HTML stays text.
   Limits: 2,000 blocks, 5,000 table cells, 50 images; rows wider than their header are refused.
2. **One layout, two writers.** Word (`word.py`): Word's own styles (Title, Heading n, List
   Bullet/Number, Quote, Caption, Table Grid) so the user can restyle in Word; each numbered list
   restarts at 1 (its own numbering instance); real hyperlinks; header rows repeat across pages.
   PDF (`pdf.py`, fpdf2): DejaVu Sans/Mono shipped in the package (3 MB, Bitstream Vera licence
   in `fonts/LICENSE-DejaVu.txt`) so text is not limited to Latin-1; headings become bookmarks;
   links are live. Letter or A4. Neither file names who made it (no author, creator, producer;
   python-docx's default "python-docx" author is cleared).
3. **Tools** (`enzo.documents.office`; toolbox `documents`, one toolbox for everything about
   documents, shared with ADR 0042's reading, sheets and web pages): `create_document` (the
   extension picks .docx or .pdf; fails if the file exists), `edit_document` (replace / insert before / insert after / delete by block
   number, numbers meaning the blocks before any change; or a new title), `document_outline`
   (numbered blocks; fenced: text may have come from the web), `export_document` (a Markdown file
   in the Enzo folder → .docx/.pdf; a picture on its own line that is inside the folder is placed,
   anything outside is never read). Each writing tool `delivers` its file (ADR 0038).
4. **Editing keeps the user's work safe.** Enzo keeps each document's content and the SHA-256 of
   the file it wrote in `.enzo/documents/<path>.json` (0600). An edit rebuilds the file from the
   content and keeps the previous file in `.enzo/history`. A file Enzo did not make, or one changed
   since (saved in Word), is never rewritten: the brain is told to make a new version, because
   rebuilding would silently drop the user's own changes.
5. **Files** are written whole or not at all (temp file + rename), straight into the Enzo folder,
   under the same path rules as the file tools (no `..`, absolute paths, hidden folder, Memory.md
   and the other protected files).
6. The **write-a-document playbook** says when to use Word/PDF and to edit by block number.
7. **Plain text never gets an office name** (2026-12-24): the text writers refuse `.docx`, `.pdf`, `.pptx`, `.xlsx`
   and the like, and name the documents toolbox. A model that wrote a letter with `create_file` left a file Word could not open.

## Not done

- Editing a .docx/.pdf Enzo did not make (needs reading input: the surfaces work).
- Nested lists (a list inside a list joins its parent), table cell formatting in PDF (cells are
  plain text), right-to-left and CJK scripts in PDF (DejaVu has no CJK glyphs; Word is fine).
- "Share" is attaching the file to the reply; sending it by email is the Gmail connector's job.
