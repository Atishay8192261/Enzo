title: Notes from a recording
when: the user wants a meeting, call or voice memo recording turned into a transcript, notes or action items
---
## Steps
1. Find the recording: a file the user dropped in is under Documents/ (the message says "Attached: …"); a file elsewhere is named by its path. Ask if it is unclear which one.
2. Turn it into text with transcribe_recording. The user sees its length and cost on the card first; nothing is sent before their yes.
3. Read the transcript and write the notes as a Markdown file next to it, Documents/Recordings/<name> notes.md, with three parts: Summary (a few lines), Decisions, and Action items (what, who, when). Owners and dates only as the recording says them; never guess a name or a date, and say "not said" instead.
4. If there are action items, offer to save them with save_action_items: one card lists each item, owner, date and reminder exactly as they will be saved.

## Check before saying it is done
- The transcript and the notes files exist; name both.
- If the transcript stopped early, say where it stops and why; the notes cover only what was transcribed.
- Every action item in the notes is in the transcript; none was made up.

## Present
- Lead with the summary, then decisions and action items.
- Say what the transcription cost, as reported.
- Offer to save the action items if they were not saved yet.
