# ADR 0112 — One Google sign-in app for everyone, shipped with the release

- **Status:** Accepted (2026-12-23). Atishay asked for one-click sign-in on every connector and said yes to a
  shared Google app for 0.4.2. This answers the open question of ADR 0026 (whose OAuth client): option C, now at B.
- **Spec:** §7.2, §8.2 to §8.4, §12.3. Builds on ADR 0026 (Google connector), 0009 (vault), 0021 (release).
- **How to use it:** `docs/connectors/google.md`. **How to run it:** `docs/ops/google-verification.md`.

## Context

Until now every user made their own Google Cloud project before Gmail, Calendar or Drive worked. Google does not let
an app sign anyone in without a registered app, but one registered app can serve everyone, if someone answers for it.

## Decision

1. **The release carries one Google app, "Enzo", in Atishay's Google Cloud project.** Continue with Google opens
   Google's page at once. Order of preference: the user's own app, then `ENZO_GOOGLE_CLIENT_ID` / `_SECRET` set for
   one install, then Enzo's.
2. **The user's own app stays as the fallback**, one click away in Accounts (`/login google own`, and back with
   `/login google enzo`). Enzo names it when the shared app's limits stop someone.
3. **The values go in at release time, never into git.** The tag build reads `ENZO_GOOGLE_CLIENT_ID` and
   `ENZO_GOOGLE_CLIENT_SECRET` from the GitHub environment `release` (only `v*` tags, which only Atishay, or Claude for
   him, may push) and writes them to `_release.json` (`.github/release/pin_sign_in.py`). Pull request builds never see
   them. A clone has none, and asks for the user's own app.
   **A release never goes out without a working pair** (changed 2026-12-23; before, a build with none went on). The tag
   build first asks Google to exchange a code nobody was given: `invalid_grant` means only the code was wrong, so the
   pair is right. Google's documents don't say whether the secret is looked at before the code, so a made-up secret
   goes first and must answer `invalid_client`. Any other answer, or none, stops the release.
4. **A shared app that stops working keeps the user's sign-in.** If Google refuses Enzo's app itself
   (`invalid_client`), Enzo says to run `enzo update` or use an own setup, and does not forget the tokens: after an
   update with a new secret they work again.

## Anyone can read these values

The client ID and secret are in a public package. Anyone can open it and read them, and there is no way to hide them
in an app that runs on the user's computer. Google counts desktop apps as public clients, which "cannot securely store
secrets" ([Manage OAuth clients](https://support.google.com/cloud/answer/15549257)). Keeping them out of git keeps
them out of secret scanners and lets them change without a commit. It does not make them secret.

**What someone could do with them:**

- Show Google's page with Enzo's name from a program of their own, and get access to the account of anyone who
  approves it. Google sends the answer only to `127.0.0.1`, so the program must already run on the victim's
  computer, or trick them into pasting the address they land on.
- Use up the shared daily limits, or the 100 new users an unreviewed app gets, with accounts of their own. Enzo's
  sign-in then stops for others until the review passes, or for the day.
- Break Google's rules in Enzo's name, so that Google suspends the app and everyone's shared sign-in ends.

**What they could not do:** read anyone's email, events or files. That needs a token, and a token exists only after a
person approves on Google's page. Enzo keeps it in the keychain on that person's computer. Neither Atishay nor anyone
with these values receives it. PKCE, `state` and `nonce` (ADR 0026) still protect each sign-in.

## Limits of an app Google has not reviewed

| Limit | What Enzo does |
| --- | --- |
| Google shows "Google hasn't verified this app". The way on is **Advanced**, then **Go to Enzo (unsafe)** | Says so while signing in |
| 100 new users in total, counted over the project's lifetime; the count can't be reset | Names the own setup beside the sign-in. Google blocks on its own page, so Enzo can't see that it happened |
| One daily limit at Google shared by everyone who uses the app | Says the limit is shared and names the own setup |

Reading Gmail and Drive are restricted scopes: the review takes weeks, needs a yearly paid security assessment, and
may be refused. A refused review ends access to those scopes for everyone on the shared app. So the review is not
requested until Atishay decides to.

## Alternatives

- **Only the user's own app (as before):** no shared limits and no shared risk, but ten minutes of Google Cloud before
  the first email. Kept as the fallback.
- **A server that holds the secret** (as Google's Gemini extension does): an Enzo-run server that every sign-in
  passes through. Ruled out in ADR 0026.
- **Values in the source:** simpler, but against the rule that no key goes into git.

## Consequences

- Atishay answers to Google for the shared app, and its privacy page must match what Enzo does.
- Google deletes an app nobody has used for six months, after an email 30 days before.
- Changing the secret: a Google app can have two at once, so a new release ships the new one before the old one is
  turned off. Turning it off ends the shared sign-in in every older version until it is updated
  (`docs/ops/google-verification.md`).
- **Not tested yet:** a sign-in with the real shared app, and a second account on a clean install. Both wait for the
  values.
