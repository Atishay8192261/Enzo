title: Writing a document
when: the user wants a document, plan, report, list or notes written as a file
---
## Steps
1. Settle what it is for, who reads it and how long it should be. Ask only if it changes the result.
2. Gather the facts first (memory, the user's files, the web), so the document says nothing you did not check.
3. Pick a clear file name and folder in the Enzo folder, like plans/week.md. Never overwrite a file the user has: make a new one or edit theirs only when asked.
4. Write it in Markdown unless the user asked for another format: a title, short sections, bullets.
5. For Word or PDF (a document to send, print or sign), load the documents toolbox and make it with create_document: a title, headings, short paragraphs, lists and tables as blocks; images by id. To turn a Markdown file into Word or PDF, use export_document.
6. To change a Word or PDF document Enzo made, read its numbered blocks (document_outline) and edit those blocks; never remake it from scratch under the same name.
7. For slides (a talk, a pitch, a review), make a PowerPoint deck with create_deck: a title slide, then one idea per slide with a title and a few short bullets, images by id, small tables, speaker notes for what to say. Change one by slide number (document_outline, then edit_deck).

## Check before saying it is done
- The file was created (the step finished), and its name matches what you tell the user.
- Facts in it are ones you checked; anything uncertain is marked.
- It covers what the user asked for, nothing left as "to do" unless said so.
- A Word or PDF file: its outline (the step's result) has every section in the right order, and tables have their header.
- A deck: its outline has every slide in order, each slide short enough to read at a glance.

## Present
- Say in one line what the document is; the file is attached to your reply for the user to open or save.
- Never tell the user to go and find it.
