# ADR 0110 — This week's spend in the Settings header

- **Status:** Accepted (2026-12-18), Claude, at Atishay's request ("check for more n build n fill the gaps").
  From the reference-app audit's "better than the reference" list: keep usage in the avatar menu, not buried in a usage page.
- **Builds on:** ADR 0055 (Spending), 0074 (Settings, one section at a time), the Settings header (PR 293).
- **Spec:** §13. No spec change. No server change.

## Context

Enzo's avatar opens Settings. What Enzo spent was only on Settings > Spending, two taps in, so a user
running scheduled tasks or helpers had no quick way to see the cost.

## Decision

1. The first Settings page's header, under the version, says what Enzo spent in the last 7 days
   ("This week: $2.37", or "Nothing spent this week"), in the same words as the Spending page.
2. The line is a button that opens Settings > Spending.
3. It is read once each time the first page opens (`GET /usage`, the Spending page's own call). If it
   can't be read, the line is left out; the Spending page says why.
4. No sections load on the first page still (ADR 0074): this is one read for the header, not a section.

## Consequences

- One request each time Settings opens.
- Tests: `Settings.test.tsx` (line, empty week, failure, no client); the Surfaces Settings test counts one read.
