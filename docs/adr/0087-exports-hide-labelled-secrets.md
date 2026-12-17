# ADR 0087 — Exports hide labelled secrets

- **Status:** Accepted (2026-12-16). R2-10.
- **Spec:** §6.2 (memory never keeps secrets), §11.3 (nothing secret in what Enzo writes for people).
- **Builds on:** ADR 0069 (export a chat as Markdown).

## Context

The chat export already redacted key shapes (`sk-…`, tokens). A secret the person typed with a label, such as
"password: hunter2", "PIN = 1234" or "my api key is …", still reached the Markdown file they keep or share.

## Decisions

1. **One function, `enzo.memory.guard.hide_secrets(text)`,** returns the text with each secret value replaced by
   `[hidden]` and its label kept ("password: [hidden]"). It uses the patterns memory refuses
   (`secret_reason`): the label words and separators (`_LABELS`, `_SEPARATOR`, shared with `_SECRET_WORDS`),
   `KEY_SHAPES`, `_TOKEN`, `_SSN` and card-like digits that pass the Luhn check. Memory's refusal is unchanged.
2. **Markup and code.** A label may carry Markdown marks (`**PIN**: 1`, `` `password = x` ``); the value stops before
   a closing mark so the mark stays. Fenced code is not skipped: a pasted config's `password = x` is hidden too.
3. **Ordinary words stay.** "I changed my password yesterday" has no separator and value, so it is unchanged. Like
   memory, "password is too short" hides "too": the check errs on the side of hiding.
4. **Where.** The chat export (`enzo.agent.export.chat_markdown`) runs `redact` (known secrets, bearer headers, masked
   keys: still `[redacted]`) and then `hide_secrets` over the whole text, and over the title used in the file name.
   Exports found: only the chat Markdown export covers chats; ideas and notes have no export of their own, and
   `export_document` (.docx/.pdf of the user's own file) is the person's own document, not chat or note text, so it
   is left as it is. The backup (`backup.py`) is separate work.

## Not done

- Values with spaces ("password is correct horse battery"): only the first word is hidden, as in memory's check.
- Retrofitting `hide_secrets` into traces or evals, which keep using `redact`.

## Verification

- `server/tests/test_export.py`: label kept and value hidden for `:`, `=`, `-`, `is`, in bold and code marks, in a
  fenced block; "password" without a value unchanged; key shapes, a card, a government ID and a long token hidden; a
  title does not name the file. Memory's tests (`tests/memory/test_memory.py`) pass unchanged.
- Mutation check: each rule broken one line at a time, each killed by a test.
