# Testing Enzo: a guide for early testers

Thanks for trying Enzo. This takes about 45 minutes. You install it, try eight short things, and
tell us what broke or felt off. Rough edges are expected: Enzo is early, and finding them is the
point.

## Before you start

- **A computer:** macOS or Linux. On Windows, use WSL.
- **A model account:** a ChatGPT plan, or an API key from Anthropic, OpenAI, xAI,
  Moonshot or Gemini. Enzo has no model of its own, so your plan or your key pays for every reply. With a key,
  set a small spending limit on the provider's site first (a few dollars is plenty for this test).
- **Optional:** a Google account (for Gmail and Calendar) and a GitHub account.
- **Keep secrets out of reports.** Paste keys only into Enzo's own hidden key prompt or the
  password box in **Settings → Accounts**. Never into an issue, a chat with Enzo, or a terminal
  command.

## 1. Install and first run (10 minutes)

Follow [Set up Enzo](../setup.md), sections 1 to 3: the curl command, then `enzo`, then connect your
model account in the guided setup.

Note for your report:

- How long the install took, and how long the first `enzo` took to show the setup.
- Any step where you didn't know what to do next.
- Anything the screen said that you didn't understand.

Then run `enzo doctor` and keep its output. Every line should start with ✓ or ·. If one starts with
✗, look it up in [Troubleshooting](../troubleshooting.md) first, and report it either way.

## 2. Try these (25 minutes)

Do them in the terminal app (`enzo`) or the web app (`enzo web`), whichever you like. Doing a few in
each is even better. Type the words in quotes, or your own version of them.

| # | Try | What should happen |
| --- | --- | --- |
| 1 | "What's in the news today?" | An answer with links to the pages it read. |
| 2 | "Remember I prefer aisle seats." Then start a new chat (`/new`, or **New chat** on the web) and ask "Which seat do I like?" | It says it's remembering, and the new chat knows. `/memory` lists it. |
| 3 | "Remind me in 2 minutes to stretch." | A confirmation with the time in your time zone, then the reminder in the chat at that minute, and a desktop notification. |
| 4 | "Make a file packing.md with a packing list for a weekend trip." | A card asks before it writes. After your yes, it says where it saved the file (in `~/Enzo`). |
| 5 | "Plan a relaxed Saturday for me." | A plan that fits what it knows about you. |
| 6 | Paste or drag a picture into the chat and ask about it. | It describes what is in the picture, or says plainly that your model can't see pictures. |
| 7 | In the web app, open **Home** and **Settings**, and resize the window narrow, like a phone. | Nothing cut off or overlapping, nothing that can't be reached. |
| 8 | Ask it to do something you'd actually want help with this week. | Your call. Tell us if it helped. |

Optional, if you connected them:

- **Google:** "What's on my calendar tomorrow?" and "Do I have unread email from today?"
- **GitHub:** "What are my open pull requests?" in a repository you gave the token access to.

Anything that sends, deletes or spends should stop on a card and wait for your yes. If something
happens without asking first, that is the most important thing you can report.

## 3. Wrap up (5 minutes)

- Run `enzo doctor` once more and keep the output.
- Run `enzo backup` if you want to keep your chats. Then, to remove Enzo, follow
  [Remove Enzo](../setup.md#remove-enzo) in the setup guide.

## How to report

Use the **Tester report** form, one report per problem:
<https://github.com/Atishay8192261/Enzo/issues/new?template=tester-report.yml>

It asks for what you tried, what happened, what you expected, your system and Enzo version, and the
`enzo doctor` output. A screenshot helps a lot.

No GitHub account? Send the same things to the person who invited you.

Also:

- **In the web app:** **Settings → About Enzo → Send feedback** opens a GitHub issue with your
  version filled in. You read it and post it yourself; Enzo sends nothing on its own.
- **Logs:** `enzo logs -n 100` shows what Enzo did. The log never holds your messages or keys, but
  read it before you paste it, and cut anything you'd rather not share.
- **What to report:** bugs, confusing words, slow steps, anything that surprised you, and the thing
  you liked most. "I didn't get what this button does" is a useful report.
