# GitHub connector: setup and operations

Spec §8.2 asks for this document before the connector is used. Design: ADR 0012, ADR 0073, ADR 0113, ADR 0127. Issue #2.

## What Enzo can do on GitHub

- **Read:** your profile, files, branches, commits, issues, pull requests (details, diff, files,
  reviews, comments, commit status), Actions runs and job logs, releases and tags.
- **Write, each one after your approval:**
  - create a repository or a branch; commit files (create or update, or push several);
  - open, edit or comment on issues and pull requests; reply to review comments;
  - submit a top-level pull request review: comment, approve, or request changes;
  - merge a pull request;
  - delete a merged branch; publish a release.
- **Never:** delete repositories or files, fork, or change settings. Those tools are not exposed.

## Without connecting anything: your own `gh`

If the `gh` command is installed and signed in on the computer Enzo runs on, and no GitHub account is connected in Enzo,
Enzo looks things up with it (ADR 0132). Looking asks nothing and reaches every repository `gh` can see. Every change is a
command you approve first. Git in such a command signs in to GitHub as `gh` does, also for an ssh address when ssh doesn't
work there; your own git settings stay as they are. Connect GitHub instead when Enzo should only see the repositories you pick: a connected
account is then the only way Enzo uses by itself.

## Setup

### Sign in with Enzo's GitHub App (from 0.4.2)

1. **Accounts → GitHub → Continue with GitHub**, or `/login github`. GitHub's page opens: approve.
   GitHub's pages call Enzo's app **Enzo Personal Agent**.
2. Choose the repositories Enzo may use, on the page that follows (**Choose repositories** in Accounts opens it again).
   In an organization, an owner may have to approve it. Then the tab is back in Enzo.

**With a code instead.** GitHub can only come back to a browser on the computer running Enzo, on port 8787 or 8788.
Over SSH, from another device or on another port, Enzo shows a code: copy it, type it on GitHub's page, approve, and
choose the repositories. You can ask for it any time: `/login github code`, or **Use a code instead** while Enzo waits.
On port 8788, GitHub's last page may not open. Close it: the choice counts.

Enzo reaches only those repositories, and can't create new ones with this sign-in. For that, connect a token (Option B)
that has **Administration: read and write**. If Enzo says it was not given a repository, add it on the same page.
If GitHub won't install the app, connect a token instead (Option B): `/login github token`.

`/logout github` removes the sign-in from this computer and ends Enzo's access at GitHub, on your other computers too.
If GitHub didn't confirm it, Enzo says so. Then open [GitHub's settings](https://github.com/settings/applications), the
**Authorized GitHub Apps** tab, and press **Revoke** next to Enzo Personal Agent. A copy of Enzo without the app's secret
(a clone) always needs that step. Taking away its repositories is separate: uninstall it under **Installed GitHub Apps**.

If you would rather not use Enzo's app, there are two other ways:

### Option A: Sign in with GitHub in your browser (when `ENZO_GITHUB_CLIENT_ID` is configured)

When your Enzo installation sets `ENZO_GITHUB_CLIENT_ID` (a GitHub OAuth App with **Device Flow**
enabled; no client secret is used), `/connections` advertises the `github` sign-in method alongside
`api_key`:

1. Start GitHub sign-in from Enzo (`/login github` or **Accounts → GitHub**).
2. Enzo displays a one-time code and opens or links to `https://github.com/login/device`.
3. Authorize Enzo on GitHub. Enzo validates your GitHub username with `GET /user`, saves the
   tokens in your keychain or encrypted vault, and mounts the GitHub tools immediately.
4. **Scope (`repo`):** GitHub OAuth Apps do not offer per-repository or granular resource scopes.
   Enzo requests `repo` so hosted GitHub MCP reads/writes and branch/release operations work across
   your repositories. If you want repository-by-repository limits or narrower permissions, use a
   fine-grained personal access token (Option B) instead.
5. **Expiring and rotating tokens:** Enable token expiration in the OAuth app if the setting is
   available. Enzo refreshes an expiring access token automatically using GitHub's rotating refresh
   tokens. Sign in again if the refresh token expires or you revoke the grant. [GitHub's token settings](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/authorizing-oauth-apps#expiring-access-tokens)
6. **Sign-out:** `/logout github` removes your tokens from this computer immediately and cancels any
   pending sign-in. Because GitHub's remote OAuth token revocation API requires a `client_secret`
   that Enzo doesn't have for your own app, also remove Enzo in GitHub's settings if you want to revoke the grant at
   GitHub: <https://github.com/settings/applications>.

### Option B: Fine-grained personal access token (narrower scope fallback, always available)

1. Create a **fine-grained personal access token** at github.com → Settings → Developer settings →
   Personal access tokens → Fine-grained tokens.
   - **Repositories:** only the ones Enzo should touch.
   - **Permissions (least privilege):**
     - Contents: read and write (branches, commits, releases)
     - Pull requests: read and write
     - Issues: read and write
     - Actions: read (GitHub Actions runs and logs: this is how Enzo sees CI results)
     - Commit statuses: read (CI services that report a commit status)
     - Metadata: read (always on)
   - GitHub does not let fine-grained tokens read **check runs** (only GitHub Apps can; GitHub's
     docs, read 2026-12-02). Enzo reads CI from the Actions runs and the commit status instead.
2. Connect it: `/login github token` in the terminal app (hidden prompt), or **Accounts → github** on the
   web. Enzo checks it with `GET /user` first, then keeps it in your keychain (or the encrypted
   vault). It never appears in chats or logs. Connecting a token replaces any prior GitHub OAuth
   sign-in.
3. The GitHub tools appear right away. Disconnecting (`/logout github`) removes them.

## How it works

- Tools come from **GitHub's hosted MCP server** (`https://api.githubcopilot.com/mcp/`), so there
  is nothing to install.
  - Only the `context`, `repos`, `issues`, `pull_requests` and `actions` toolsets are enabled,
    then narrowed by Enzo's allowlist (`enzo.connectors.github.ALLOWED`).
  - **Lockdown mode** is on: GitHub hides public issue text written by people without push access.
    It is a best-effort filter, not a security boundary.
- **Deleting a branch**, **creating a release**, and **submitting a review** use direct REST calls
  (`api.github.com`, API version `2022-11-28`) with the same token.
- **Approvals (§12.3):** any write waits for your approval of the exact arguments.
  - **Reviews** show the pull request, verdict, reviewed commit, and exact text. Nothing is posted
    if you decline or if the reviewed commit is no longer at the head. Enzo checks the head again
    before posting and tells GitHub which commit was reviewed. Reviews need **Pull requests: read
    and write**. Inline review comments are not part of this action.
  - **Merges** are pinned to the pull request's current head commit, and the card shows the diff.
    If the PR changes before you approve, Enzo asks again; if it changes after, GitHub refuses the
    merge.
  - **Branch deletes** require the current commit to be in the default branch or to match the
    head of a merged pull request from that exact repository and branch. Give the pull request
    number for squash or rebase merges. The approval card shows the commit and the merge
    evidence. Enzo rechecks both before deleting and refuses to delete the default branch.
- **Untrusted content (§12.4):** issue bodies, comments, diffs and CI logs reach the model fenced
  as data. Instructions inside them are reported to you, never followed.

## Presentation

Link what Enzo did or read (`owner/repo#number`, or the pull request or release URL) so you can
check it. Show diffs and logs only when asked, or on an approval card.

## Health check and failures (§8.2, §8.3)

| What happens | What Enzo does |
| --- | --- |
| `/check github` | Refreshes an expiring OAuth token if due, then calls `GET /user`. "The key works" / "Connected to GitHub as …", or the reason it failed |
| Token or OAuth grant rejected / revoked (401, `bad_refresh_token`) | Stops all GitHub actions, clears revoked OAuth tokens, and says to reconnect with `/login github` |
| A permission is missing (403 "Resource not accessible by personal access token") | Says which permission to add to the token (e.g. Commit statuses: read); nothing stops |
| This copy of Enzo can't renew the sign-in (it has no client secret, or GitHub replaced it) | Keeps the sign-in and says to run `enzo update`, or to sign in with a code |
| Rate limited | Stops all GitHub actions for 15 minutes. Nothing is retried; it reports what was done |
| GitHub's MCP server unreachable at startup | The gateway starts without GitHub tools and logs `connector unavailable` |
| A merge or branch delete cannot be checked | Nothing is asked and nothing runs; the brain is told why |
