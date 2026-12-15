# ADR 0053 — The daily brief: the user's day, put together in code

- **Status:** Accepted (2026-12-04).
- **Decision from Atishay (2026-12-03):** "credible features like Muse", starting with a daily brief.
- **Builds on:** ADR 0021 (reminders), 0022 (scheduled tasks), 0026 (Gmail and Calendar), 0031 (watches), 0051 (feed).

## Context

A personal agent should say each morning what the day holds, without being asked. Enzo already reads the calendar and
email (Google's read-only tools, as watches do), and keeps what is due, goals and birthdays. A scheduled task could
ask a model to write a brief, but every run would spend the user's quota and read email text through a model, where
a planted subject line could try to steer it.

## Decisions

1. **A third kind of scheduled job (`brief`, migration 0026).** It reuses the reminders' wall clock (late after a
   sleep, missed days skipped, ADR 0021), its chat timeline, the feed, `/scheduled` and `/cancel`. A task's
   `running_since` claim keeps two from running at once; `Schedule.recover` ends one that was going at a stop.
2. **Put together in code, no model call.** Free, the same every time, and nothing it reads can steer anything. Parts:
   calendar today (local midnight to midnight; cancelled events left out; all-day first), what is due today
   (reminders and tasks), unread email in the inbox (count, newest five by subject and sender; Gmail lists a
   conversation's newest message first), goals due within 7 days or past due (with steps left), birthdays in the
   next 7 days. A first line counts them ("Fri 4 Dec: 3 events, 4 unread emails."): the notification and the feed.
3. **A part that cannot be read says why, under "Not included"; the rest still comes.** Not connected, a refused
   sign-in or a rate limit read through the same path a watch uses (`Sources.call`, §8.3).
4. **Outside words are inert.** Each subject, sender and title is one printable line, cut short, with `[ ] < > `` \`
   replaced, so nothing turns into a link, an image or markup in either app. The text reads as plain text (the
   terminal's `/brief` card) and as Markdown (a reply in the chat). `show_brief` returns it as outside content.
5. **One at a time, set only with the user's yes.** `set_daily_brief(at, every_day | weekdays)` asks with when and what
   it reads: from then on Enzo reads their email on its own. A new one replaces the old in the same transaction. It
   runs until cancelled: it costs nothing. Both tools sit in the "schedule" toolbox.
6. **Where it arrives:** the chat it was set in (a line "🌅 Daily brief", then the brief as a reply), the feed, a
   desktop notification with the first line, and live in the terminal's open chat. `GET /brief` and the terminal's
   `/brief` put one together now, in the app's zone.

## Optional Gmail reply drafts (EZ-17)

Once a daily brief is scheduled, ask Enzo to turn on Gmail drafts or type `/brief drafts on`.
The approval names the Gmail account, model use, write scope and expiry. Drafting is off by
default. Approval lasts seven days unless the user asks for a different duration, up to thirty
days. It belongs to the active brief and the connected Google account. Replacing the brief
turns drafting off. Use `/brief drafts off` in the terminal or ask Enzo in chat and approve the
change. Existing drafts stay in Gmail.

The scheduled brief checks up to 24 recent unread inbox threads, skips threads already answered by
the account, and saves up to three replies. The model sees one fenced email at a time without
tools or chat history. Enzo pins the recipient and original message itself. It checks the
proposed text for private details and leaves flagged replies alone. The runner can only call
Gmail's draft creation endpoint for writes. It never sends mail, attaches files or expands
Google scopes. The [Gmail draft API](https://developers.google.com/workspace/gmail/api/reference/mcp/tools_list/create_draft)
threads each reply using the original message ID.

The brief reports confirmed drafts and connector problems. It checks consent again before
sending any email content to the model or saving a draft. An attempt is recorded before a
write so an ambiguous Gmail failure does not create another draft for the same message later.
Drafting stops for that run if Gmail rejects the sign-in or limits requests. On-demand briefs
stay read-only and make no model calls.

## Not built

- **Telegram delivery:** not a focus now (Atishay, 2026-12-03), and it would send email subjects to a third party.
- **Web live push:** the web app shows the brief in its chat and the Feed, like reminders; it does not push live
  events into the chat on screen.
- **Weather, news, travel times:** each needs another account or service; a scheduled task can add them.
