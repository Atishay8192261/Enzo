# ADR 0109 — Connections: Connected and Suggested tabs

- **Status:** Accepted (2026-12-18), Claude, at Atishay's request ("build all 15" reference-app gaps; this is gap 10,
  the reference app's Connected / Suggested connections).
- **Builds on:** ADR 0074 (Settings), 0098 (sign in to a connector), the popular connectors list.
- **Spec:** §9.3. No spec change.

## Context

The reference app's Connections page has two tabs: what is connected, and what you could connect next. Enzo's page was one long
list: connectors, then popular services, then the add form, and it never showed the Google or GitHub accounts that
live in Settings > Accounts, so "is my Gmail connected?" had no answer on the Connections page.

## Decision

1. **Two tabs, Connected and Suggested.** The page opens on Connected when anything is connected (a connector, or a
   Google or GitHub account) and on Suggested otherwise. Adding a connector switches to Connected.
2. **Connected** lists connected accounts first ("Google · the account", Manage), then the connectors as before.
   With nothing connected it says so and offers "See suggestions".
3. **Suggested** lists the accounts not yet connected (Set up), then the popular connectors and the add form.
4. **Accounts stay in Accounts.** Manage and Set up open Settings > Accounts; sign-in code is not duplicated. Only
   Google (Gmail, Calendar, Drive) and GitHub are listed, because those are the accounts Enzo can connect. Model
   providers (OpenAI, Anthropic) are not services and stay out. Microsoft 365 and Slack are left out until Enzo can
   connect them.
5. Where the page has no way to open Accounts (a client without it), the account rows are left out.

## Consequences

- One place answers "what is connected". The add form moves under Suggested, one tap away.
- Tests: `Connectors.test.tsx` (first tab, account rows, empty state, no Accounts); App and Surfaces tests switch tab
  where they add a connector.
