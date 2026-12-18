# ADR 0077 — Read-only note folders

**Spec** — §6.3 and §12.4. Research brief EZ-18. See [Khoj’s notes search](https://docs.khoj.dev/features/search/).

Ask Enzo about decisions and preferences in Markdown or text files you already keep. Grant a specific folder with `enzo notes add FOLDER`. Run `enzo notes` (or `enzo notes list`) to list the grants with their numbers, and `enzo notes remove` with a number or the folder to revoke one. A grant applies on the machine running Enzo.

The existing local search index ranks chunks by meaning and by words. A note can be searched when asked for and is excluded from automatic recall. Results carry the file path and one-based line number and are presented as untrusted source text. If the selected chat model runs outside the machine, it receives the matching excerpts when Enzo uses them to answer.

Only Markdown and plain text up to 256 KB per file are scanned. Text can use UTF-8 or BOM-marked UTF-16. Hidden paths, credential filenames, links, protected folders and Enzo's own storage are excluded. The reader checks file stamps, hashes changed content, and verifies the live file again before returning a result. Removing a grant deletes its indexed copies and leaves the original files and prior chat history in place. The grant provides read-only search access.

Enzo backups and deploy archives omit note folder grants, cached note text and the derived search index. Add any note folders again after a restore or move: `enzo backup` and `enzo restore` say how many were left out (a count in the manifest, never the folders). Chat history can still contain excerpts already used in an answer.

## Verify

1. Create notes for air travel and theatre seats in separate files outside the Enzo folder.
2. Grant that folder and ask a differently worded question about air travel. Check the answer and cited line.
3. Change the note and ask in a fresh chat. Check that the new preference is used.
4. Remove the grant and run the query again. Verify both files still exist and search returns no results.
