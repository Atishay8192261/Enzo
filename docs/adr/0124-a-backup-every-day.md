# ADR 0124 — Enzo backs itself up once a day

- **Status:** Accepted (2026-12-24), from the engineering gaps Atishay asked for on 2026-12-23.
- **Spec:** §11 (stored records persist). Builds on ADR 0068, 0021 and the copy made before an update (#458).

## Context

A backup was made only by someone who ran `enzo backup`, or before an update that changes the database. A damaged
database, or a chat deleted by mistake, had nothing to go back to for everyone else.

## Decision

1. **Once a day while Enzo runs**, when the newest one is a day old and something was said since. An unused Enzo makes no
   copies of the same, which would push out the older ones. It is no reason for Enzo to stay on.
2. **In `~/Enzo-backups/automatic`, the last three.** The user's own backups are another folder and are never removed.
3. **Never in the way:** `enzo backup --automatic` runs as a process of its own at low priority, a minute after a start
   at the earliest. Closing Enzo ends it, and it leaves no half-made file.
4. **Never fills the drive:** three of them, at their largest, must fit in a tenth of the free room. Else none is made.
5. **A failure is said** once, after two in a row an hour apart, with the reason.
6. **`ENZO_AUTO_BACKUP=off`** turns it off. The hosted demo never makes one.

## Consequences

- It is on the same drive: it does not survive a dead disk or a lost laptop. `enzo backup --to` another drive does.
- **What the person deletes or asks Enzo to forget stays in these copies** until three newer ones replace them. That is
  three days of use, and longer for an Enzo that is not used. `docs/privacy.md` says so.
- Sign-ins and keys are never in it, as in every backup.
