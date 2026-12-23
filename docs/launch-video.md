# Launch video: script and shot list

A short video (about 2.5 minutes) for recruiters, hiring managers and first users. Goal: in one
watch they see what Enzo does, that it asks before it acts, that it runs on their own computer, and
how to install it. Atishay records it himself, once Enzo is ready to show.

## Before recording

- **A clean Enzo:** a fresh user account on the Mac, or `enzo backup`, then remove Enzo and install
  again ([Set up Enzo](setup.md#remove-enzo)). The first run only shows on a fresh install.
- **Accounts signed in beforehand, off camera:** ChatGPT (or a key), Google, GitHub. No key, token or
  password on screen at any point.
- **Sample data only:** a Google account and a GitHub repository made for the video, with a few
  invented emails, events and an open pull request. No real inbox, contacts or chats.
- **Screen:** web app at 1440 × 900, light look (dark for one shot). Browser zoom 100%. Hide the
  bookmarks bar and other tabs. Turn on Do Not Disturb, except for the reminder shot.
- **Terminal:** a large font (18 pt or more), a plain theme, an empty folder.
- **Recording:** macOS screen recording (Shift-Command-5), or any recorder that captures 60 fps.
  Record each shot on its own, so a retake costs one shot.
- **Sound:** record the voiceover separately, after the cut, so it fits the shots.
- **Try every shot once** before recording. Real models answer differently each time, so pick asks
  that give short, stable answers.

## Script

Times are targets. Voiceover in quotes, kept short so the screen does the talking.

| # | Time | On screen | Voiceover |
| --- | --- | --- | --- |
| 1 | 0:00–0:08 | Home in the web app at morning: the sky, the clock, today's plan, calendar and inbox widgets. | "This is Enzo, a personal AI agent that runs on your own computer." |
| 2 | 0:08–0:20 | Terminal: the curl command typed, the install finishing, then `enzo`. Speed up the waiting (2× to 4×). | "One command installs it. Your chats, memory and files stay on your machine." |
| 3 | 0:20–0:35 | The web first run: **Wake Enzo up**, the name step, **Give Enzo a brain** with Continue with ChatGPT, then "I'm awake." | "You bring your own model: your ChatGPT plan or your own API key. Enzo ships no model and no account." |
| 4 | 0:35–0:55 | Ask: "What's in the news today?" The answer streams in with links to the pages it read. Hover one link. | "Ask it anything. It searches, reads the pages, and shows you where each fact came from." |
| 5 | 0:55–1:15 | Ask: "Find a free hour tomorrow and put 'Gym' on my calendar." The plan, then an approval card with the exact event. Click **Approve once**. | "When Enzo wants to change something, it stops and shows you exactly what. Nothing is sent, booked or deleted without your yes." |
| 6 | 1:15–1:30 | Ask: "Remember I prefer aisle seats." New chat: "Which seat should I pick on my flight?" The reply uses the aisle seat. Show **Used 1 memory** under it. | "It remembers what matters across chats, and shows you what it used. Say /forget and it's gone." |
| 7 | 1:30–1:45 | Ask: "Remind me in 1 minute to stretch." Cut to the minute: the reminder in the chat and the notification. | "Reminders and scheduled tasks run in the background, even with the app closed." |
| 8 | 1:45–2:05 | Ask: "Review my open pull request in enzo-demo." The steps run, a summary of the diff and CI, then a review card waiting for approval. | "Connect GitHub, Gmail, Calendar and Drive, or your own tools. Every write still asks first." |
| 9 | 2:05–2:15 | The same chat on a phone-width window, then dark look. | "In the terminal, in the browser, or on your phone." |
| 10 | 2:15–2:30 | The README's "How I built this" section, then the curl command on a plain background with the GitHub link. | "I built Enzo with AI coding agents, with every decision written down and about 3,000 tests. Try it: one command, link below." |

About 2 minutes 30 seconds. If it runs long, cut shot 9 first, then shot 7.

## Shot list

| # | What to record | Setup before it | Check before keeping it |
| --- | --- | --- | --- |
| 1 | Home, still, 8 s | Google connected with sample events and mail; record in the morning or set the clock | Widgets show sample data only |
| 2 | Terminal install + first `enzo` | Enzo removed; empty folder; big font | No username, hostname or path you don't want shown in the prompt |
| 3 | Web first run, 4 steps | Fresh install, `enzo web` | Model step shows **Continue with ChatGPT**; sign-in tab finished off camera |
| 4 | News ask, full answer | Web search works (a Tavily key avoids running out mid-take) | At least two links in the answer |
| 5 | Calendar ask, approval card, approve | Google connected; a free hour tomorrow in the sample calendar | Card shows the event title and time; the event then appears |
| 6 | Memory, two chats | No memories yet (fresh install) | "Used 1 memory" shows under the second reply |
| 7 | Reminder arriving | Do Not Disturb off; notifications allowed for the browser or terminal | The notification is on screen |
| 8 | Pull request review | GitHub token for the sample repo only; one open PR with a small diff | Card waits; don't approve on camera unless the review text is good |
| 9 | Phone width + dark look | Narrow the window to about 390 px; switch the look in Settings | Nothing cut off |
| 10 | README section + end card | README open on GitHub; end card made in any editor | The curl command is readable for 3 seconds |

## After recording

- Cut out every wait longer than a second, or speed it up and say so with a small "2×" in the
  corner.
- Captions on: many people watch without sound.
- Blur anything personal that slipped in (a notification, an email address, a path).
- Check the final cut once with sound off and once on a phone.
- Upload, then add the link to the README under **Quick start**.

## Facts the voiceover relies on

Check each one is still true on the day of recording:

- One-line install for macOS and Linux (setup guide, section 1).
- Your own model account: ChatGPT sign-in or an API key; no model ships with Enzo (provider accounts
  doc).
- Data on your machine: database, memory and files in your home folder (setup guide, "Where Enzo
  keeps things").
- Approval before sending, changing or deleting (approval cards, ADR 0014 and ADR 0049).
- Links to the pages read (citations), "Used N memories" (ADR 0084), reminders in the background
  (ADR 0021), GitHub reviews wait for approval (GitHub setup doc).
- "About 3,000 tests" and "over 100 decision records": count again before recording
  (`ls docs/adr | wc -l`, and the test count in the latest CI run).
