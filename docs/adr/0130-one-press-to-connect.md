# ADR 0130 — One press connects an account, on the screen where it is offered

- **Status:** Proposed (2026-12-24), from Atishay's words after his first real GitHub sign-in: "it took me first to this
  page, which I think is of no reason … get rid of them". Waits for security's look and one real press for GitHub and one
  for Google on his Mac.
- **Spec:** §8.2, §10.3. Builds on ADR 0127 (GitHub in one click), 0112 (Google) and 0120 (services in one press). Replaces
  the last part of ADR 0109's rows: Google and GitHub no longer open Accounts to be connected.

## Context

The web app offered to connect an account in ten places. Two signed in: the cards in Settings → Accounts, and Continue with
ChatGPT in setup. The others opened Accounts, where the person had to find the card and press again, then find the way back.
Setup and Accounts also each had their own copy of the ChatGPT sign-in.

## Decision

1. **A button that says connect or sign in starts that sign-in.** The service's page opens in a new tab, in that same press.
2. **It says how it goes under the button, and the person stays where they are.** When it is done, that place shows it: the
   row says Connected, or the card is gone and Home says who signed in.
3. **One way to do it:** `useSignIn` in `clients/web/src/SignIn.tsx`. Accounts, setup, Home, Chat and Connections all use
   it, so a blocked tab, a cancel, "Use a code instead" and Google's warning are the same everywhere.
4. **Where more is needed, that opens, once.** No Google sign-in app in this Enzo: Accounts opens with its setup steps
   showing. A browser on another device: GitHub gives a code.
5. **"Connect a model account" is Continue with ChatGPT**, the only model account with a sign-in, and "Use another account or
   an API key" beside it opens Accounts.
6. **An account connected on one screen is known on the others at once.** Setup, Home and Chat used to find out later, or
   after a reload.
7. **Home doesn't ask for Google a third time:** the "Connect Google so Enzo can…" card stays away while the Calendar or
   Inbox widget offers it. On a wide screen, "Enzo can do more" stays away while the chat beside it asks for the same.
   Today's brief names the parts it left out, not "connect Google in Settings", with one Connect button for each account that
   no other card or widget on Home offers.
8. **No key box is open in Accounts until someone asks for it.** An account that only takes a key (Claude, Grok, Kimi, Google
   Maps) has one Connect button that opens its box; where there is a sign-in, the key is behind "Use an API key instead" (for
   GitHub, "Use a token instead"). One box at a time. Nobody loses a way to connect (Atishay, 2026-12-24: "keep grok, kimi").
   "Not connected" is gone: the button beside it says the same.
9. **Tavily is on no screen.** Atishay replaces it with Enzo's own search (ADR 0128). No card, no setup step, no `/login`
   word. The gateway leaves it out of the accounts it lists unless it is connected, so whoever connected it can still sign
   out. Web search goes on using it without an account, with a saved key or sign-in where there is one, until Enzo's own
   search takes over. That change also deletes the sign-in routes and the vault code.

## Consequences

- Until Enzo's own search is the default, someone who runs out of searches can only wait: there is no account to raise the
  limit with. So points 1 to 8 can go out alone, and point 9 is best released together with the own search.

- Nothing changes in the gateway: the same addresses, one-time links and checks.
- Phone pings still open Settings: they need a choice there.

## How to verify

1. A new Enzo: in "Make Enzo yours", press Connect on GitHub. GitHub's page opens at once. Approve, choose repositories, and
   go back: setup is on the same step, and GitHub says Connected.
2. The same for Google.
3. Skip setup with nothing connected: Continue with ChatGPT works from Home and from Chat.
