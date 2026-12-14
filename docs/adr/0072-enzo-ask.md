# ADR 0072 — `enzo ask`: one message from a shell or script

- **Status:** Proposed (2026-12-14). EZ-14 in `docs/research/delegation-backlog-2026-12.md` (provisionally numbered
  0070 there; 0068–0071 are taken by open PRs, so this is the next free number; renumber on landing if that changes).
  The code is a draft on `claude/enzo-ask-draft` (`a91aecd`), handed to the Mac session, which owns EZ-14 and its
  verification (handoff issue #129).
- **Spec:** §10 (surfaces), §12.3 (exact approvals, never skipped).
- **Builds on:** ADR 0006 (gateway turns over SSE), ADR 0016 (the `enzo` launcher starts the gateway), ADR 0049
  (session approvals), ADR 0060 (`device` and zone in the message's context part).

## Context

People want to run Enzo from a shell script, a cron job or another agent: Codex has `codex exec`, Claude Code
`claude -p`, Antigravity `agy -p`. Enzo only had its two interactive apps. Those tools can also skip approvals
(`--dangerously-skip-permissions`); Enzo must not, since its actions reach the user's mail, calendar and accounts.

## Decisions

1. **What the user types:** `enzo ask "what's on my calendar tomorrow?"` prints the reply on stdout as it streams and
   exits. `--json` prints one line, `{reply, chat_id, model, cost_usd, status, approvals}`. `--chat ID` continues that
   chat, `-c` the most recently active one (`last_active`), otherwise a new chat is made. `--remote` / `--local` pick
   the gateway as the other commands do.
2. **The same path as the apps:** `enzo.ask` talks to the gateway over HTTP (`httpx2`) through the launcher's
   `_gateway` (started if needed): `POST /conversations`, then `POST /conversations/{id}/turns` with
   `device: "cli-ask"` and the local zone, reading the SSE events to `done`. No second code path into the loop.
   `origin` stays "user": the user typed the words.
3. **Piped text:** stdin, when it is not a terminal, is added after the words as `"<words>\n\nPiped in:\n<text>"`
   (alone if there are no words). It must be UTF-8 and at most 100 KB (`MAX_PIPED`); more is refused with a plain
   reason, never cut silently.
4. **Never approved from here, and no flag to skip.** A gated step ends the run with status `waiting_for_approval`:
   stderr says "Waiting for your approval in Enzo: <summary>" for each card and how to open the chat (`enzo -c` or the
   web app). The card waits in the apps; approving it there resumes the turn as usual.
5. **Session approvals given in the apps do not cover `ask` runs.** The service reads the device back from the turn's
   own user message (`_device_of`, the context part), so a resume after an approval in the apps still runs with no
   rules. A script never inherits a "yes for this session" the user gave while watching.
6. **Exit codes for scripts** (`EXIT`): 0 done, 1 anything else (refused, failed, the connection closed early),
   2 no connected account, 3 waiting for approval, 4 stopped or rate limited. Ctrl+C asks the turn to stop
   (`POST /conversations/{id}/stop`, as Esc does in the apps) and exits 4.
7. **Errors in words:** an unknown chat (404), a busy chat (409), nothing to continue for `-c`, or empty input each
   print one plain line on stderr and exit 1.

## Not built

- A JSON event stream (`--stream-json`) for agents that want each step; `--json` is one result at the end.
- Picking a model per run (`/model` in the apps sets it for the chat).
- Temporary `ask` runs: each run lands in an ordinary chat and shows up in `/chats`.

## Open before this is accepted

The draft has never run outside this cloud session. On 2026-12-14, `uv run pytest tests/test_ask.py` there gave
13 passed, 4 failed, and `ruff check` reported 9 findings (8 long lines, one RUF015) in `tests/test_ask.py`:

- The streaming test expects spaces between words. The fake brain (`brain/fake.py`) streams words split on spaces,
  without the spaces, so the printed text runs together. Fix the test's brain or its expectation, then check that real
  streaming output is unchanged.
- Two tests expect the card's summary ("Send an email: hi") but get the tool name `send_email`, because the test tool
  has no summary and `ask` falls back to `data["tool"]`. Tool names must never reach users (§10.3): fall back to a
  generic line, as the apps do.
- The session-approval test expects the command's summary to name `tmp_path`, but the summary names the folder
  differently. Assert on the summary the gateway actually sends.
- With no account (exit 2) or a rate limit (exit 4), the plain output prints the loop's raw text ("I could not get an
  answer: …"). The apps word each `failure` for their surface (#25); `ask` should too ("Connect a model account:
  run `enzo setup`").
- The Mac session's open item: check the `cli-ask` resume and session-grant behaviour (decision 5) end to end against
  a real gateway, plus a live `enzo ask` on the Mac, before the PR.

## Tests

`server/tests/test_ask.py`: message assembly (words, pipe, empty, over 100 KB, not UTF-8), each ending's exit code,
SSE parsing, a streamed reply with `--json`, a gated step that waits in the apps with its approval pending in the
store, a session rule that covers the apps but never an `ask` run (also after a resume), `-c` and an unknown chat,
no account (exit 2), and the command end to end through `cli.main` with a piped stdin.
