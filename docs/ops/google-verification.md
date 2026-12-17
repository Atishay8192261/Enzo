# Google verification: an Enzo client that works with no setup

Today every user makes their own Google Cloud client (`docs/connectors/google.md`, steps 1 to 6). Once Google
verifies an Enzo client, Enzo ships it (`BUNDLED_CLIENT` in `server/src/enzo/accounts/google.py`) and `/login google`
works at once. Bring-your-own stays: `ENZO_GOOGLE_CLIENT_ID` / `ENZO_GOOGLE_CLIENT_SECRET`, or the pasted client
file, still win. The steps only Atishay can do are in issue #199. This page is what to give Google.

## Before you submit

- **Home page:** <https://github.com/Atishay8192261/Enzo> works if Google accepts a GitHub page as the app's home.
  If it does not, publish `docs/` with GitHub Pages and verify `atishay8192261.github.io` in Google Search Console.
- **Privacy policy:** [`docs/privacy.md`](../privacy.md), at a public URL on the same domain as the home page.
- **Client type:** Desktop app, with **Use this client for an AI-powered agent** ticked (Google's MCP servers refuse
  other sign-ins). For a desktop app Google does not treat the client secret as secret, so shipping it in the code is
  expected.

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

**Restricted scopes.** Reading Gmail and `drive.readonly` are likely to be restricted. Verifying a restricted scope
needs a yearly security assessment (CASA) by a third party, which can cost money. If that is not worth it yet, submit
only the sensitive scopes (sending, drafts, Calendar, `drive.file`, `openid`, `email`). Then Enzo uses the verified
client for those and asks for the user's own client only to read Gmail and Drive. That split needs a small code
change; ask Claude.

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

## While Google reviews

A client in **Testing** works for up to 100 test users added by email, with sign-ins that end after 7 days. A client
**In production** but unverified works for anyone, behind Google's "hasn't verified this app" screen, until it reaches
100 users.
