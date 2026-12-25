# Enzo's GitHub App: its settings and its secret

One GitHub App, **Enzo Personal Agent**, signs everyone in (ADR 0113, ADR 0127). This page is for Atishay: what its page
at GitHub must say, where the secret lives, and how to change it.

## What the app's page must say

**Settings → Developer settings → GitHub Apps → Enzo Personal Agent → Edit → General**, with the names seen there on
2026-12-24. The client secrets are on the app's **Credentials** page.

| Setting | Value |
| --- | --- |
| Redirect URI, first | `http://127.0.0.1:8787/auth/github/callback` |
| Redirect URI, second (**Add redirect URI**) | `http://127.0.0.1:8788/auth/github/callback` |
| Allow wildcard matching, for both | off |
| Request user authorization (OAuth) during installation | off: it would switch the setup URL off |
| Enable Device Flow | on: the code is the backup |
| Setup URL | `http://127.0.0.1:8787/auth/github/installed` |
| Redirect on update | off |
| Webhook | not active |
| Private keys | none: Enzo needs none, and one could act as the app everywhere |

The first Redirect URI matters: GitHub uses it when an app names none. GitHub's documents still call it the callback URL.
Sign-ins should run out after 8 hours and be renewed. That setting (Expire user authorization tokens) is not on this page
any more: look under **Optional features**. Enzo works either way.

`enzo.accounts.github` holds the same addresses (`CALLBACK_PORTS`, `CALLBACK_PATH`, `INSTALLED_PATH`). A port that is
missing here ends on an error page at GitHub, so change both together.

## Where the secret lives

In the GitHub environment named `release`, as `ENZO_GITHUB_CLIENT_SECRET`, beside Google's two values
([google-verification.md](google-verification.md)). Never in the repository, an issue or a chat. The "python package" job
checks it with GitHub, with a code nobody was given, and stops the release if it is missing or refused. The tag
`v0.0.0-signin-check…` asks both Google and GitHub without releasing. Anyone can read the value in the published package:
ADR 0127 says what that allows.

## Changing it

An app can have more than one client secret, so nobody has to be cut off.

1. On the app's **Credentials** page, press **New secret**. The old one keeps working. GitHub shows the new one once.
2. Put it in `ENZO_GITHUB_CLIENT_SECRET` in the `release` environment.
3. Release a new version, and check a sign-in with it.
4. Give people time to update. Then delete the old one.

Step 4 ends one-click sign-in, and renewing it, in every version released before step 3. Those copies keep the sign-in
and say to run `enzo update` or to sign in with a code.

## Trying a build that ships no secret

A clone, or a build from a pull request, has none and signs in with a code. To try one click there, set
`ENZO_GITHUB_CLIENT_SECRET` for that one run, and run it on port 8787 or 8788. The one in the `release` environment can't
be read back: make a second secret for the test, and delete it after.
