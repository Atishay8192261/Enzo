# ADR 0106 — Send feedback opens a GitHub issue that the user posts

- **Status:** Accepted (2026-12-18), Claude, at Atishay's request ("build all 15" reference-app gaps; this is gap 14,
  the reference app's Submit Feedback).
- **Builds on:** ADR 0074 (Settings), 0100 (the new look).
- **Spec:** no spec change.

## Context

The reference app has Settings > Submit Feedback: Bug or Other, a text box, an attachment and Submit. Enzo runs on the user's own
computer and has no Enzo-run server to send reports to. Posting for the user (a token, a bot account) would make a
public post in their name without their look, and would put a write token in the client.

## Decision

1. **About Enzo has "Send feedback".** It opens Bug | Other, a text box and "Open on GitHub". Nothing opens until
   they write something.
2. **Enzo posts nothing.** "Open on GitHub" is a link to the repository's `issues/new` with the title, body and a
   label prefilled (`bug` or `feedback`), the Enzo version added to the body. It opens in a new tab with
   `noopener noreferrer`. The user reads it there, adds a screenshot (GitHub's own attachment) and submits it.
3. **The address stays under GitHub's limit.** A long report is cut to fit (about 7.5 KB of address) and says so.

## Consequences

- No new server route, token or secret. Feedback needs a GitHub account; someone without one can't post.
- The repository address is in the client (`FEEDBACK_REPO`). A fork changes it there.
