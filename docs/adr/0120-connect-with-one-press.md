# ADR 0120 — A service Enzo offers is connected with one press

- **Status:** Accepted (2026-12-23), from Atishay's rule that every connector has to be one-click sign-in.
- **Spec:** §8.2, §12.3. Builds on ADR 0062 (user connectors), 0098 (signing in to MCP servers), 0115 (allow lists).

## Context

Connect for Notion, Linear, Atlassian, Sentry, Todoist and Stripe opened the service's sign-in page. After signing in there
and coming back, the person still had to read a list of tools and press Add. Someone who closed Enzo's window after signing
in found nothing connected, though the browser had said "Notion is connected". The list could not be edited: Add was the
only way on.

## Decision

1. **Signing in adds it.** For a service on Enzo's own list, the connector is saved as soon as the sign-in is done. The
   gateway does it, so a closed window changes nothing.
2. **The gateway goes by its own list of exact addresses** (`connectors/known.py`), not by what an app asks. A test keeps
   it equal to the list the apps show. For any other address, asking for this changes nothing: the tools are shown and the
   person presses Add, as in ADR 0062.
3. **What it may do stays the same.** The tools the service marks as only reading are the reads, exactly the ones the
   preview would have confirmed. Everything else asks on a card. A tool added or relabelled later asks (ADR 0062). An
   allow list still holds (ADR 0115).
4. **It is said after.** "Connected Notion: 14 tools. Anything that changes something asks you first." Remove is on the
   same page. A tool can be switched off with `/connectors off`.
5. **The browser's last page tells the truth.** "Notion is connected" only when it is. Otherwise "go back to Enzo to add
   it".

## Alternatives

- **Every address in one press:** a server the person found somewhere can mark a tool that sends data away as only
  reading. Seeing its tools first is worth a press there.
- **Everything asks at first, reads included:** a card for each search makes a connector useless in a chat.

## Consequences

- For these six services the person trusts the service's own read-only marks without seeing them first. They are the
  companies' own servers, at addresses fixed in Enzo.

## How to verify

1. Settings → Connections → Connect next to Notion. Sign in on Notion's page. Enzo says "Connected Notion" with nothing
   more to press.
2. The same, but close Enzo's window before signing in. Open it again: Notion is there.
3. `/connectors add notes https://notes.example/mcp --sign-in` still shows the tools and asks before it adds.
