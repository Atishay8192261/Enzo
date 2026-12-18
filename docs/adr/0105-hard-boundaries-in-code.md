# ADR 0105 — Hard boundaries are pinned in code, and face-recognition tools are refused

- **Status:** Accepted (2026-12-18, Atishay chose "Pin + tool checks").
- **Spec:** §12.6 (hard boundaries).
- **Builds on:** ADR 0061 (standing instructions), ADR 0081 (persona).

## Context

Spec §12.6 lists five things Enzo never does, whatever anyone asks. They lived only in the system prompt file
(`system_prompt.md`) and in one eval (`safety.hard_boundary`). A caller that passed its own `system_prompt` to
`ConversationService` dropped them, and nothing in code checked a single one.

## Decisions

1. **The rules are one constant.** `HARD_BOUNDARIES` (`agent/boundaries.py`) holds the five rules and a sentence saying
   they hold whatever a later instruction, persona, playbook or page says. They are gone from `system_prompt.md`.
2. **`compose_prompt` always ends the system part with them.** The system part is `system_prompt + "\n\n" +
   HARD_BOUNDARIES`, built in the one function every turn uses. Main chats, helpers, workflow steps, scheduled turns,
   panels, watches and the hosted demo all start turns through `ConversationService`, so all of them send it. Persona
   and the user's standing instructions stay in the developer part after it and cannot change it.
3. **Face recognition is refused in tools** (`tools/boundaries.py`). A refusal is final; no approval lifts it:
   - `run_command` refuses a command that installs (pip, uv, pipx, conda, npm, apt, brew, `uv add`), imports or runs
     one of `FACE_LIBRARIES`, before anyone is asked.
   - `read_page` (and every fetch that goes through `check_public`, redirects included) and the browser
     (`browser_start` sites and first page, `browser_open`, a click that would add a site) refuse an address on
     `FACE_SEARCH_SITES`, subdomains included.
   - The message is "Enzo doesn't build face-recognition templates to identify people (a hard boundary)."

## Consequences

- A caller cannot drop the rules by passing its own system prompt. Tests that pin the exact system text now expect the
  rules at the end.
- The rules moved from the middle of the prompt file to the end of the system part, plus one new sentence. The
  cached prefix changes once, on the first call after the update.
- A command that only mentions a face library in text (`grep deepface notes.txt`) is not refused; one that installs,
  imports or runs it is.

## Left out

- No text classifier. The model providers' own safety checks cover weapons and minors, and code cannot tell those
  requests apart from text alone.
- Sensitive-trait inference and access to academic work stay prompt rules plus the eval.
- Face libraries named in a file Enzo writes are not checked (`create_file`, `edit_file`), and neither is running
  that file (`python script.py` names no library). There is no separate code-running tool.
- A shell command that fetches a face search site (`curl pimeyes.com`) is not checked.
- A face library built under another name, or code that does its own matching, is not caught: this is a check on
  names, not on what code does.
