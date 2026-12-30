# ADR 0113 — Sign in with GitHub through Enzo's own GitHub App

- **Status:** Accepted (2026-12-23), after a security review of the plan. The app was registered on 2026-12-22
  (Pacific): its name and public client ID are in `enzo.accounts.shipped.GITHUB_APP`.
  **The way of signing in is replaced by ADR 0127** (one click; the code stays as the backup). The rest stands.
- **Spec:** §8.2, §8.3, §12.3. Builds on ADR 0012 (GitHub connector), 0073 (device flow), 0112 (one-click sign-in).

## Context

Every connector that offers a sign-in must connect in one click. GitHub's sign-in existed (ADR 0073) but only for
people who registered an OAuth App and set its ID. Shipping one OAuth App for everyone would work, but its `repo` scope
gives Enzo write access to every repository the user can reach.

## Decision

1. **Enzo ships one GitHub App**, "Enzo Personal Agent" ("Enzo Agent" was taken), and signs in with the device flow.
   Only its public client ID and its name are in the package. There is no secret: the device flow needs none, and
   neither does renewing the sign-in.
2. **The user chooses the repositories**, on GitHub's own page, right after signing in. Enzo opens that page in the
   terminal app, and the web app links to it. The choice can be changed at any time (Accounts, GitHub, Choose
   repositories). In an organization, an owner may have to approve it.
3. **Permissions:** Contents, Issues and Pull requests: read and write. Actions, Checks and Commit statuses: read.
   Metadata: read. Each is used by a tool Enzo has. Workflow files and repository settings are out of reach.
4. **No new repositories with this sign-in.** `create_repository` needs Administration: write, over every repository
   given. It is left out, so the brain is never offered it. A personal access token can still have it.
5. **A repository Enzo was not given says so.** GitHub answers "not found" for a private one, or "not accessible by
   integration". Enzo adds in plain words that the user can add it, with the link, instead of calling the token bad.
6. **The other ways stay:** a personal access token, and `ENZO_GITHUB_CLIENT_ID` for someone's own OAuth App, which
   wins over Enzo's and keeps asking for `repo` as before.

## Alternatives

- **One OAuth App for everyone:** nothing to install, but all-or-nothing access. Refused in the security review.
- **GitHub's one-step install and sign-in:** needs a client secret and a public callback address.

## Consequences

- Two pages at GitHub the first time: enter the code, then choose repositories.
- Anyone can use the public client ID to show GitHub's page with Enzo's name. They still need the user to type the
  code and approve, so Enzo's own screens show the code only after the user asked to sign in.
- Signing out forgets the tokens here. Ending the access at GitHub is the user's step, in GitHub's settings, as before.
  That page opens on another tab, so the message names Authorized GitHub Apps, Revoke and the app's name, and says that
  taking away its repositories is separate (Installed GitHub Apps).
- Enzo cannot see why an install failed at GitHub, only that no repository was given. So the sign-in and Check say what
  is left, and name the token as the way on when GitHub refuses. If GitHub refuses the app itself, Enzo says to update
  or use a token, and never blames a client ID the user did not set.
- **No private key is made.** Enzo needs none, and one can act as the app at every account that installed it. GitHub does
  not let an app's only key be deleted, so making one can't be undone. GitHub's settings page asks for a key before the
  app can be installed, but its documents do not say so: an install from a second account decides, once 0.4.2 is out.
- **Not tested yet:** the real app, and its token against GitHub's hosted MCP server. GitHub's documents say the server
  accepts sign-ins from GitHub Apps, and name only the browser flow, not the device flow.
