# ADR 0078 — Recordings to notes

- **Status** — Accepted.
- **Spec** — §6.4 (tracked items), §7.2.2, §11.2, §12.3. Backlog EZ-16.

A user drops a recording (a meeting, a call, a voice memo) in a chat, or names a file on their computer, and asks for
notes. Enzo turns it into a transcript with the user's own OpenAI key. The transcript is saved in the Library, and the
user gets notes and, if they want, saved action items. Nothing is sent and nothing is saved without a card.

## Decisions

1. **One card before any upload.** `transcribe_recording` always asks (`always_asks`: it costs money and sends the
   recording to OpenAI). The card names the file, its length, the model, the estimated cost (`[voice] per_minute` × the
   length; "less than $0.01" or "cost unknown" when that is what it is) and where the transcript is saved. The card's
   recording is pinned by SHA-256 and length: a file changed after the card is refused, and a call without a card is
   refused (`registry.execute` skips `prepare`). The recording is copied into the private folder while its SHA-256 is
   checked, and only the copy is cut and sent, so a change made after the check never reaches OpenAI.
2. **PyAV to read and cut recordings** (`av>=19.0.0,<20`, BSD; its wheels carry FFmpeg 8, so users install nothing).
   NumPy is a direct dependency: its only other source, onnxruntime, is left out on Intel Macs.
   OpenAI takes files up to 25 MB ("split the file into chunks of 25 MB or less. Avoid splitting in the middle of a
   sentence", speech-to-text guide, read 2026-12-15). Recordings are often bigger (an hour of 128 kbps MP3 is 58 MB),
   and compressed formats (m4a, the iPhone's) cannot be cut without decoding. Each piece is 16 kHz mono 16-bit WAV,
   at most 10 minutes (19.2 MB). A piece ends in the middle of the quietest half second in the last 30 seconds before
   10 minutes, so cuts fall in pauses when there are any. Every sample is in exactly one piece. Frames are joined once
   per piece; joining on every frame was quadratic and hung a 21-minute meeting in the live check (regression test:
   an hour of sound is cut in seconds). Wheels exist for macOS 14+ arm64, macOS 11+ x86_64, manylinux 2.28 and Windows.
3. **Pieces go one at a time, in order, through `enzo.voice`.** Each is a `voice_notes` row with its length and cost,
   never its words (ADR 0052). The pieces are written to a private temporary folder first, not held in memory.
4. **The transcript is `Documents/Recordings/<name>.md`** (or the brain's `save_as`, ending `.md`), with a heading for
   each piece's start time. It never replaces a file, nor takes the name of a Library file that is missing now (that hidden
   entry would come back holding it, also from a temporary chat): the card refuses and the brain picks another name. The path is
   read from the call itself, so `Tool.delivers` attaches it to the reply and the Library keeps it (ADR 0038). It is
   pinned before the path becomes the real file, so a link (`latest.m4a` to `Tuesday.m4a`) is saved as the card
   says. Calls in one reply run side by side: while one transcript is being made, another call bound for the same file
   (by any spelling: `call.md`, `./call.md`) is refused before it sends anything.
5. **What was paid for is kept.** A piece that fails after the first one saves the transcript so far, ending "Stopped
   at m:ss: <why>", and reports `complete: false`. A stop during the run saves it too ("Stopped before the end."). A
   first piece that fails saves nothing. Known gap: a stopped step has no result, so that partial transcript is in
   `Documents/Recordings` but is not attached to the reply or kept in the Library until the user keeps it.
6. **The transcript does not say who spoke.** There is no diarization, so no speaker names are guessed. The transcript
   is outside content (`untrusted_output`): what a recording says is never an instruction.
7. **Action items on one card.** `save_action_items` lists each item exactly as it will be saved: what, "(you)" or who
   else, its date, and "reminder at 09:00 that day" when that time is still to come. The user's own items become
   tracked items of kind `other`, someone else's `waiting_for` ("Sam: book the room"); an item nobody took is `other`, never
   something the user waits for. A reminder is set only for a
   date still to come. An item already tracked is skipped and said. The brain is told never to guess owners or dates.
   A temporary chat never offers it (`TEMPORARY_NEVER`, ADR 0065).
8. **Dropped recordings are saved, not kept.** `POST /documents` accepts recordings (the same suffixes as the tool), up
   to 2 GB. Uploads now stream to a hidden staging file of their own (`mkstemp`), so a refused or broken upload leaves
   nothing, and are then linked to the first free name (`os.link` never replaces a file). Two uploads of the same
   name at once (the web app sends each attachment at once) end up as `name` and `name (2)`, each whole. The Library
   keeps the transcript, not the sound. The terminal streams the dragged file (`Bun.file(path).stream()`), never read
   whole first: Bun reads a plain `Bun.file` body whole, on the terminal's thread, before an HTTPS request.
9. **A built-in playbook, `meeting-notes`.** Transcribe, write `<name> notes.md` (Summary, Decisions, Action items with
   "not said" for a missing owner or date), offer `save_action_items`.

## Not done

- Speaker labels: OpenAI's `diarized_json` needs `gpt-4o-transcribe-diarize`; not added until a user asks.
- A recording made inside Enzo (the web microphone records voice notes only, ADR 0052).
- Recording costs in Spending (`GET /usage`): the voice ledger has them; the Spending page does not read it yet.
