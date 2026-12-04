# ADR 0052 — Voice notes: speak a message, read it, then send it

- **Status:** Accepted (2026-12-04).
- **Decision from Atishay (2026-12-04):** voice notes become text with the user's own OpenAI account; the web app
  first; no speaking back yet.
- **Builds on:** ADR 0009 (accounts and vault), ADR 0015 (brain HTTP transport), ADR 0045 (media made with the
  user's own accounts, a cost ledger).

## Context

Spec §10.3: "Voice notes and live voice must be supported if a voice surface is built, with voice selection
persisted." Enzo ships no models (bring your own account), so speech becomes text with an account the user connected.

Checked 2026-12-04 on developers.openai.com (`/api/docs/guides/speech-to-text.md`, `/api/docs/pricing.md`):

- `POST /v1/audio/transcriptions` with `gpt-transcribe`, $0.0045 a minute. `gpt-4o-transcribe` and `whisper-1` are
  deprecated (shut down 2027-02-26). The reply is `{"text", "languages", "usage"}`; `usage` is
  `{"type": "duration", "seconds"}` for a model billed by the minute.
- Files up to 25 MB: flac, mp3, mp4, mpeg, mpga, m4a, ogg, wav, webm. No length limit is documented.
- Speaking text aloud: the `/v1/audio/speech` models shut down 2027-01-06, and their replacement is a live voice model
  with no reliable "read this text exactly". So Enzo does not speak yet.

## Decisions

1. **The user's own OpenAI API key.** A ChatGPT sign-in (plan usage) covers the Responses API only, so voice notes
   need a key (`/login openai`). Without one, `GET /voice` says so in words and the microphone button shows that
   reason when pressed; nothing is recorded.
2. **One request, one charge.** The gateway sends the recording once (`max_retries=0`, the brain transport). Its type
   comes from its bytes (webm from Chrome and Firefox, mp4/m4a from Safari, ogg, wav, flac, mp3), never from a
   header; anything else is refused (415) before anything is sent. Over 25 MB is refused while it streams in (413).
   The request itself must say `application/octet-stream` or `audio/*`: a web page can send a body without a type, or
   as text or a form, to any address without the browser asking first, and the gateway has no token by default, so a
   page the user visits could otherwise spend their credit. A browser sends the app's type to another site only after
   a CORS check the gateway never answers.
3. **The words go in the message box, never straight into the chat.** The user reads and edits them, then sends as
   usual: a mishearing never becomes an instruction. Sending waits while a note becomes text.
4. **Nothing kept but the ledger.** The audio is not stored or logged. Each call is a `voice_notes` row (account,
   model, size, seconds, cost, how it ended, latency) without the words (migration 0025). The log line has seconds and
   bytes only.
5. **The price before the first word.** The button's hover text names the account and the price per minute from
   `brains.toml [voice]` (sourced and dated, like every price).
6. **Web first.** A microphone button next to "+": red with a timer while recording, stopped by a press or after 10
   minutes (a forgotten microphone never runs on; Opus audio stays far below 25 MB). Each press asks the gateway again
   first, so a key disconnected since never opens the microphone for nothing. Leaving the page lets the
   microphone go. The words land in the chat that was open when the recording stopped. Browsers record only on
   localhost or https: elsewhere the button says so.

## Not built

- **Speaking replies, live voice, and a chosen voice** (spec §10.3's other half): waits for a speech model that reads
  text exactly, and for Atishay.
- **The terminal app:** recording from a terminal needs a native audio library per OS.
- **Other providers:** `[voice] provider` names one; only OpenAI's endpoint is built.
