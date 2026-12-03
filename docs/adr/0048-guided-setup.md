# ADR 0048 — Guided first run, the search model in Enzo's release, and native Python on Apple Silicon

- **Status:** Accepted (2026-12-03).
- **Decisions from Atishay (2026-12-03):** "First run is a guided setup, then the chat (`enzo setup` re-runs
  it) … each step checks it worked (✓) before moving on; a 30-second tour of what to try at the end", and
  "Search by meaning: keep the proven open model, hosted in Enzo's own GitHub release". Issue #84.
- **Builds on:** ADR 0009 (accounts and the vault), 0013 (Sign in with ChatGPT), 0016 (one-line install,
  verified downloads), 0026 (Google with the user's own OAuth client), 0030 (search by meaning), 0035
  (desktop control and its permissions), 0046 (Telegram).

## Context

A new user ran `enzo` and landed in an empty chat: nothing said that Enzo needs a model account, and the
extras (web search key, Google, GitHub, Telegram, Mac permissions) were found only by reading docs or
`/help`. Each already had a flow (`/login …`, `/check`, `/telegram pair`, `enzo doctor`), but no path
through them.

The search model was downloaded from Chroma's S3 bucket only: a third party's hosting that Enzo does not
control. And on an Apple Silicon Mac with Intel Homebrew, `uv` picked the Intel Python, so Enzo ran under
Rosetta, where ONNX Runtime has no build: search by meaning was off with no way out (#84).

## Decisions

### Guided first run (terminal first)

1. **The terminal app runs it, with the flows that exist.** `Setup.tsx` is a screen over the chat. Every
   account goes through the same calls as `/login`: Sign in with ChatGPT, the hidden key prompt (keys are
   never drawn, only dots), the Google OAuth client file, the Telegram token and pairing code. Nothing
   new holds a secret.
2. **Order:** the model account first (Sign in with ChatGPT where offered, or any model provider's key
   with the link to make one), then Web search (Tavily), Google (the five console steps from
   `docs/connectors/google.md`, links on lines of their own), GitHub (the fine-grained token and its exact
   permissions, Commit statuses: Read included), Telegram (@BotFather, token, then the pairing code), and
   on a Mac only, Screen Recording and Accessibility. Each step has a one-line why and Skip; the model
   step's skip says Enzo cannot reply without one.
3. **Each step is checked before it counts:** a key is checked by the provider when it is saved, then
   `/check` runs (`POST /connections/{provider}/check`); Google shows what its check read ("Gmail works.
   Google Calendar works."); Telegram's token is checked with getMe, and the step is done only once the
   pairing code paired; the Mac step asks the gateway (`GET /setup/desktop`), which runs doctor's own
   permission checks in the process that will use them. A failed check shows the reason, what to fix,
   **Try again** and **Skip**. A step for an account already connected runs its check on entry, so
   `enzo setup` later doubles as a health check.
4. **Remembered once finished.** `POST /setup/done` writes `setup.json` (when, which version; no secret)
   next to `connections.json`. `enzo` opens the setup while `GET /setup` says not done; `enzo setup`
   (`--setup` to the terminal app) and `/setup` open it any time. Quitting midway records nothing: the
   next `enzo` asks again. Esc skips the remaining steps (they stay unmarked) and goes to the tour.
5. **The tour** lists up to six things to ask, the ones for what is connected first (inbox and calendar
   with Google, CI with GitHub, a morning plan on Telegram, an app task on a Mac), then general ones
   (remember, remind, compare, make a PDF). Enter opens the chat.
6. **Web:** not built. The web app's Accounts panel already connects everything; a first-run panel there
   is left for later (the decision put the terminal first).

### The search model in Enzo's release

7. The release workflow's `model` job downloads the archive from its source and checks its SHA-256, its
   size and every file Enzo keeps from it with Enzo's own `fetch` (`.github/release/fetch_model.py`);
   the GitHub release attaches it as `enzo-model-all-MiniLM-L6-v2-7dbbc90.tar.gz`. The install rehearsal
   fetches it from a local mirror of the release.
8. Enzo tries `…/releases/download/v<its version>/<asset>` first (`ENZO_RELEASE_BASE` mirrors it, as for
   the terminal app), then the source. Any failure of the first (missing asset, other bytes, no network)
   moves to the second; the pinned hashes decide either way. `ENZO_EMBEDDING_MODEL_URL` still replaces
   both.

### Native Python on Apple Silicon (#84)

9. `install.sh` asks uv for `cpython-3.13-macos-aarch64` when `sysctl -n hw.optional.arm64` is 1 (the
   hardware decides, even when the shell itself runs under Rosetta); uv downloads it if the Mac has none.
   Elsewhere it asks for `3.13` as before. The copy `enzo deploy` sends is the same file.
10. `enzo.rosetta.under_rosetta()`: Python is x86_64 on a Mac whose `hw.optional.arm64` is 1. Then
    `enzo doctor` marks search by meaning ✗ with the fix (`enzo update`), `/memory` says the same, and
    `enzo update` reinstalls Enzo on the arm64 Python (`uv tool install --upgrade --python …`; uv
    recreates the tool's environment when the interpreter changes, checked with uv 0.11.32). Words-only
    search keeps working meanwhile and says so.

## Consequences

- A first run asks for one account and offers the rest, with checks; nothing is set up silently.
- The search model no longer depends on Chroma's bucket staying up, and a tampered copy is refused
  wherever it comes from.
- Not verified here: a real Mac (the arm64 request, `enzo update` moving an Intel install, System Settings
  links `x-apple.systempreferences:…Privacy_ScreenCapture` / `Privacy_Accessibility`), real ChatGPT,
  Google and Telegram accounts, and a tagged release run. The laptop test covers them.
