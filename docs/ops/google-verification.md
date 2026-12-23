# Enzo's shared Google app: running it, and Google's review

From 0.4.2 a release carries one Google app, so Gmail, Calendar and Drive connect in one click (ADR 0112). The user's
own setup still works and wins over it. This page is for Atishay: where the values live, how to change them, and what
Google asks for in a review.

## Where the values live

In the GitHub environment named `release` (**Settings → Environments**), as two secrets: `ENZO_GOOGLE_CLIENT_ID` and
`ENZO_GOOGLE_CLIENT_SECRET`. The environment takes only tags matching `v*`, which only Atishay, or Claude for
him, may push. Never put the values in the repository, an issue or a chat. The "python package" job reads them, asks
Google whether it accepts them (with a code nobody was given, so nobody is signed in), and stops the release if they are
missing or refused. It says why, never the values.

To ask Google without releasing, for example before a release or after changing the secret, push a tag that starts with
`v0.0.0-signin-check` (`git tag v0.0.0-signin-check-1 origin/main && git push origin v0.0.0-signin-check-1`). It runs
only that check (`.github/workflows/check-sign-in.yml`) and builds and publishes nothing. Delete the tag afterwards.

## Changing the secret

Google allows two secrets at once, so nobody has to be cut off.

1. In Google Cloud, open **Google Auth platform → Clients → Enzo** and press **Add secret**. The old one keeps
   working. Google shows the new one once.
2. Put the new one in `ENZO_GOOGLE_CLIENT_SECRET` in the `release` environment.
3. Release a new version, and check a sign-in with it.
4. Give people time to update. Then **Disable** the old secret in Google Cloud.

Step 4 ends the shared sign-in in every version released before step 3. Those copies say to run `enzo update` or use
an own setup, and keep the user's sign-in, so it works again after the update. If the secret is being abused, do step
4 as soon as step 3 is out.

Google deletes an app that nobody has used for six months, and sends an email 30 days before.

## Before you ask for a review

- **A refused review costs access.** Google says that access to sensitive and restricted scopes then "will no longer
  work", for everyone on the shared app. Without a review Enzo keeps working for its first 100 new users.
- **The 100 can't be reset.** It counts new users over the project's lifetime.

- **Home, privacy and terms pages:** Google wants them on a domain Atishay owns and has verified in Google Search
  Console, so a GitHub address does not do. They go on atie.dev, with the same text as
  [`docs/privacy.md`](../privacy.md). When one changes, change both.
- **Client type:** Desktop app, with **Use this client for an AI-powered agent** ticked (Google's MCP servers refuse
  other sign-ins). Google counts a desktop app as one that can't keep a secret (ADR 0112).

## The scopes, and why Enzo needs each

Google's console shows each scope's class (non-sensitive, sensitive or restricted). Paste these reasons into
**Data access**.

| Scope | Why Enzo needs it |
| --- | --- |
| `openid`, `email` | To show which Google Account is connected ("Connected as …"). Nothing else. |
| `gmail.messages.readonly` | To find and read the emails the user asks about, summarise the inbox in the daily brief they turned on, and read threads they labelled `Enzo` as tasks. It does not read settings and cannot change or delete email. |
| `gmail.send` | To send an email, reply or forward, only after the user approves the exact message on a card. |
| `gmail.drafts.create` | To save a new draft the user asked for, so they can finish it in Gmail. |
| `calendar.events.readonly` | Read-only sign-in: list and read events, for questions and the daily brief. |
| `calendar.calendarlist.readonly` | To know which calendars the user has, so a question about "my work calendar" finds it. |
| `calendar.events.freebusy` | Read-only sign-in: find a free time without reading event details. |
| `calendar.events` | To add, change, delete or answer an event, each after the user approves it on a card. Google's Calendar MCP server accepts no narrower scope for writes. |
| `drive.readonly` | To find and read the Drive files the user asks about (Docs, Sheets, Slides, PDFs). |
| `drive.file` | To save a new text file the user approved. It can change only files Enzo made. |

**Restricted scopes.** Reading Gmail and `drive.readonly` are restricted. Their review takes about six weeks, is not
guaranteed, and needs a yearly security assessment (CASA) by a third party, who sets the price. If that is not worth it
yet, submit only the sensitive scopes (sending, drafts, Calendar, `drive.file`, `openid`, `email`). Then Enzo uses the
shared app for those and the user's own setup only to read Gmail and Drive. That split needs a small code change; ask
Claude.

## The demo video Google asks for

Record one unlisted YouTube video, about 3 minutes, in English:

1. Show the OAuth consent screen with the app name `Enzo` and the client id visible in the address bar.
2. Sign in, untick nothing, and allow.
3. In Enzo, ask "what are my unread emails from today?": Gmail read.
4. Ask Enzo to reply to one; show the approval card with the exact text, approve, and show the sent mail in Gmail:
   `gmail.send`.
5. Ask for a draft and show it in Gmail's Drafts: `gmail.drafts.create`.
6. Ask "what is on my calendar tomorrow?", then "add lunch with Ada on Friday at 1"; approve the card and show the
   event in Google Calendar: Calendar scopes.
7. Ask "find my trip notes in Drive" and read one, then "save these notes as a new Drive file"; approve and show it in
   Drive: Drive scopes.
8. Run `/logout google` and show Enzo gone from <https://myaccount.google.com/connections>.

## Testing or in production

An app in **Testing** works for up to 100 people added by email, with sign-ins that end after 7 days. An app **in
production** but not reviewed works for anyone, behind Google's "hasn't verified this app" screen, until it has had 100
new users.
