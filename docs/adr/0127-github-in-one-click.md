# ADR 0127 — GitHub signs in with one click, and no code to type

- **Status:** Proposed (2026-12-24), for 0.4.2. Atishay said yes to the idea on 2026-12-23. It waits for a security
  review, for him to make the app's client secret, and for one real sign-in on his Mac.
- **Spec:** §8.2, §8.3, §12.3. Replaces the choice of sign-in in ADR 0113 (its points 1 and 2, and its alternative
  "GitHub's one-step install and sign-in"). The app, its permissions and everything else there stand. Follows ADR 0112.

## Context

ADR 0113 signs in with GitHub's device flow: the user copies a code from Enzo and types it at GitHub, then chooses
repositories. It ships no secret. Every other sign-in in Enzo is one press, and GitHub's can be too: an app on the
user's computer may use GitHub's normal sign-in page and get the answer on `127.0.0.1`, as Google's does here.

## Decision

1. **Continue with GitHub opens GitHub's sign-in page, and GitHub sends the browser back to Enzo** at
   `http://127.0.0.1:<port>/auth/github/callback`. Each attempt has its own `state` (accepted once) and PKCE verifier.
2. **Then the same tab goes on to GitHub's page for choosing repositories**, if none was chosen before, and comes back
   to `http://127.0.0.1:8787/auth/github/installed` (the app's setup URL). Someone who already chose skips this page.
3. **The two stay separate steps: "Request user authorization (OAuth) during installation" stays off.** It joins them on
   one page, but GitHub's documents say that Enzo can then not choose the return address, and don't say that `state`
   or PKCE work there. Without them, an answer can't be tied to the press that asked for it. It also does nothing for
   someone who installed the app before.
4. **Nothing in the return from the second page is believed.** GitHub warns that its `installation_id` can be made up. Enzo
   reads none of that address and asks GitHub, with the user's own token, whether any repository was given.
5. **The app's client secret ships in the release**, put in by the tag build from the `release` environment
   (`ENZO_GITHUB_CLIENT_SECRET`), as ADR 0112 does for Google. Never in git. The tag build checks it with GitHub first
   and stops if it is missing or refused.
6. **The typed code stays as the backup**, where a browser can't come back to Enzo: this copy has no secret (a clone),
   Enzo runs on a port GitHub was not told about, the web app is open on another device, the terminal app runs over
   SSH, or the user asks for it (`/login github code`, **Use a code instead**).
7. **Renewing** a sign-in made this way needs the secret, and one made with a code must not send it. The vault notes which
   it was. Sign-ins from before have no note and are renewed as before. When the secret is missing or was replaced, Enzo
   says to update and **keeps the sign-in**.

## Ports

Enzo runs on one port, 8787 unless `ENZO_PORT` says otherwise. If another program has it, Enzo doesn't start, and names
`ENZO_PORT=8788`: it never picks a port by itself. GitHub's rule that any port of `127.0.0.1` matches is written for
OAuth Apps only. For GitHub Apps the page says the address must match exactly. So the app lists both ports, 8787 and
8788, and any other port uses the code. An app has one setup URL, so on 8788 Enzo shows a link instead of going on by
itself, and says that the last page may not open.

## Anyone can read the secret

It is in a public package, and PKCE does not change that. GitHub's own advice for apps on a user's device is to ship
the secret and use PKCE.

**Someone who has it could:**

- Show GitHub's page with Enzo's name from a program of their own, and get access to the repositories of someone who
  approves. GitHub answers only to the two addresses above, so that program must already run on the victim's computer
  while Enzo does not hold the port, or trick them into pasting the address they land on.
- Do that without a new approval page for someone who already approved Enzo, if GitHub skips the page then. Its documents
  don't say. A program that runs as the user can already use Enzo itself.
- Renew a sign-in whose refresh token they stole. For a sign-in made with a code, that never needed the secret.

**They could not:** read or change anyone's repositories, list who uses Enzo, or act as the app. Those need a token from
a person's approval, or the app's private key, and Enzo has made none. They can't answer a sign-in that Enzo started:
that needs the verifier, which stays in Enzo's memory.

**Compared with the code:** the public client ID alone lets anyone, anywhere, send a person a code to type and get access
once they do. GitHub advises against leaving that on for this reason. The new way needs a program on the victim's
computer. The code stays on for the backup, so that risk stays too, but Enzo no longer teaches people to type one.

## Alternatives

- **Only the code (ADR 0113):** no secret to ship or replace. A code to type, and GitHub's page for desktop apps
  still recommends it. Its page on best practices prefers the normal sign-in with PKCE. Kept as the backup.
- **One page for both** ("Request user authorization during installation"): see point 3.
- **A server of Enzo's that keeps the secret:** every sign-in would pass through it. Ruled out in ADR 0026 and 0112.
- **Wildcard matching of the return address:** GitHub warns that it can leak sign-ins, and it doesn't cover ports.

## Consequences

- The first time: approve, choose repositories, and the tab is back in Enzo. No code and no key. Next time: at most the
  approval page.
- A new secret: a GitHub App can have two at once, so a release ships the new one before the old one is deleted.
  Deleting it stops one-click sign-in and renewal in older versions until they update. The code works there meanwhile.
- **Signing out ends Enzo's access at GitHub** when this copy has the secret, for a sign-in made with a code too: it
  asks GitHub to delete the app's authorization, as Google's sign-out does. GitHub then ends every token Enzo has for
  that person, so Enzo on their other computers is signed out as well, and the next sign-in should show the approval
  page again. GitHub's other call ends one token, and its page doesn't say what happens to the refresh token. Its call for
  leaked tokens needs no secret, but it is meant for tokens found in public and tells the owner so. The repositories stay
  chosen: that is the app's installation, which only the user can remove.
- **Tested with the real app and a real secret** on a Mac, 2026-12-24: the release check, one click on both ports,
  choosing a repository, renewing, and staying signed in after a restart.
- **Not tested yet:** ending the access at GitHub on sign-out, its token against GitHub's hosted MCP server, and an
  organization whose owner must approve.

Read on 2026-12-24, in copies stored between 2026-10-23 and 2026-12-10: GitHub's pages on
[user access tokens](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-a-user-access-token-for-a-github-app),
[the callback URL](https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/about-the-user-authorization-callback-url),
[the setup URL](https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/about-the-setup-url),
[renewing](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/refreshing-user-access-tokens),
[OAuth App sign-in](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/authorizing-oauth-apps),
[ending an app's access](https://docs.github.com/en/rest/apps/oauth-applications),
[ending leaked tokens](https://docs.github.com/en/rest/credentials/revoke) and
[best practices](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/best-practices-for-creating-an-oauth-app).
