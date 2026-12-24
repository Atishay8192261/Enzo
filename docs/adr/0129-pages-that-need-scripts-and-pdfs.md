# ADR 0129 — Pages that need their scripts, and PDFs, are read like any other page

- **Status:** Accepted (2026-12-24). Part of Enzo's own web agent (ADR 0128).
- **Spec:** §7.2.4 (text-fetch), §12.4 (untrusted content)
- **Amends:** ADR 0011 decision 2 and its last consequence ("PDFs, JavaScript-only pages … not built yet").

## Context

`read_page` fetched HTML and never ran it. A page that writes its text with scripts came back empty, and a PDF was
refused, so research skipped papers, manuals and many shops. The browser a task drives (ADR 0027) could open them, but it
asks for approval, shows a window and carries the profile's cookies: too much for reading one page.

## Decisions

1. **PDFs:** `read_page` takes `application/pdf` up to 20 MB and reads it with `pypdf`, already used for the user's own
   files. It stops once it has the text asked for. A watch still reads text pages only.
   A PDF of 9 KB can take many minutes to read, and a thread cannot be stopped: two such reads ended all page reading
   until a restart (security review of this change). So each one is read by a process of its own
   (`enzo.documents.apart`), two at a time, with none of Enzo's settings or keys. It is ended after 20 seconds or 1 GB,
   when the turn is stopped, and by its own processor limit if Enzo is gone. After 12 seconds it begins no new page and
   gives the pages it has.
2. **Scripts:** when a page answered 200, has scripts and gave fewer than 400 characters of text, it is opened in a
   hidden browser (`enzo.browser.reader`) and its text is taken once it stops growing. No new package: it is the
   installed Chrome, through Playwright.
3. **That browser has no network.** It is given a proxy nobody listens on. Each script or piece of data the page asks
   for is fetched by Enzo's own client, which refuses private addresses at connect time and checks every redirect
   (`tools/pinned.py`). So a page cannot use the browser to reach the user's router, a cloud's metadata address or Enzo
   itself, not even by a name that changes its answer.
4. **It is nobody, and only looks.** A new empty profile each time. GET only. No pictures, styles, frames, downloads,
   web sockets or service workers, no going to another address, at most 150 requests, 15 MB and 15 seconds.
   It is sandboxed, or not opened: as root on Linux, where Chrome has no sandbox, such a page reads as it did before.
5. **No approval**, as `read_page` needs none: the same address goes out, and nothing here can act for the user. The
   check for private details in the address stays.
6. **A refusal stays a refusal.** A page that answered 403, 429 or anything but 200 is never tried again with the browser,
   and a robot check is never worked on. The browser says it is Enzo, with the same name `read_page` sends.

## Consequences

- A page that loads its text by POST (some GraphQL sites) still reads as empty: allowing it would let a page make
  Enzo send things.
- A PDF takes 0.3 seconds more, for the process to start.
- The user's own PDFs (the Library, `read_document`) are still read on a thread.
- Reading such a page takes a few seconds and starts a browser. One at a time.
- Without a browser on the computer, the failure is the one it always was.
