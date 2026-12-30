# Enzo privacy policy

Last updated: 30 December 2026.

Enzo is a personal AI agent that runs on your own computer (or on a machine you own and deploy it to). This policy
says what Enzo does with your information, including the data it reads from your Google Account when you connect
Gmail, Google Calendar or Google Drive.

## Who runs Enzo

You do. Enzo is open-source software (<https://github.com/Atishay8192261/Enzo>) that you install and run yourself.
Enzo's developers run no server that your data passes through, and they cannot see your chats, memories, email,
events or files.

## What Enzo stores, and where

Everything Enzo keeps is on the computer that runs it:

- Your chats, what Enzo remembers about you, people, goals, notes and settings are kept in Enzo's own database and
  folders on that computer.
- Passwords, API keys and sign-in tokens (including Google's) are kept in the operating system's keychain or in an
  encrypted vault, never in chats, logs or the database.
- Enzo's log records what happened (for example "a tool ran"), never what was said, and removes keys and tokens.

## Personal things you tell Enzo

Enzo remembers what you tell it about yourself so it can help, including personal things such as your health,
beliefs or money you owe. The first time it keeps one of those, it tells you. These memories stay on the computer
that runs Enzo, and Enzo never puts them in an email, form, post or search unless you ask it to. You can see every
memory with `/memory` or in the web app under Settings, Memories. Delete any memory in Settings > Memories, or
with `/forget`. Deleting a memory also takes its words out of every chat where Enzo used it: the memory note sent
with your message and the results of Enzo's memory tools. What you typed yourself stays until you delete the chat,
and Enzo's own replies, its summaries of long chats and chat search keep what they already said. Backups made
before still hold it. That includes the ones Enzo makes by itself once a day, in `~/Enzo-backups/automatic`: three
newer ones replace them, or delete them yourself. The database keeps deleted text on disk until it reuses the
space. Forgetting a person, or one fact about them, works the same way. `/memory sensitive on` stops Enzo keeping
these topics at all.

What could hurt you if Enzo forgot it (an allergy, a medical need, what you never eat), and the same for people you told
it about, goes to the AI model you chose with every message, so it is never missed. The list in Settings, Memories marks
your own facts "always in mind", and "Not always" there stops it for one.

What you give Enzo (what you type, upload or let it read) is yours to decide. Enzo does not scan your pictures or
files for private details before using them.

## When Enzo searches the web

Enzo sends the words of a search to the public sites that fit it: Wikipedia and Wikidata, GDELT (world news), Hacker News
(its search is run by Algolia), Stack Overflow, GitHub and arXiv. For news it also reads Deutsche Welle's news feed, which
gets none of your words. For weather it sends the place you ask about to Open-Meteo. When the chat runs on ChatGPT or
Claude, that company's own web search gets the words too. If the words hold a private detail Enzo knows about you, it
asks you first. Like any site you visit, these sites and the pages Enzo reads see your internet address.

## Google user data

When you connect your Google Account, Enzo asks Google only for the access the features you chose need (see
[What Google is asked for](connectors/google.md#what-google-is-asked-for-least-privilege)). With it, Enzo:

- **reads** email, calendar events and Drive files only when you ask it something that needs them, or for a feature
  you turned on (the daily brief, a watch you set, or emailing Enzo a task with the `Enzo` label);
- **writes** (sends an email, saves a draft, adds or changes an event, saves a new Drive file) only after you approve
  the exact content on a card. It never deletes email, changes labels or settings, or shares, moves or deletes Drive
  files.

To answer you, Enzo sends the relevant parts of that data to the AI model provider you chose in Enzo's settings (for
example Anthropic or OpenAI), under your own account with that provider, or to a model running on your own computer.
That provider's terms govern what it keeps. Otherwise it goes only where
you tell Enzo to send it, such as an email you approve.

Enzo's use and transfer of information received from Google APIs adheres to the
[Google API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy), including
the Limited Use requirements. In particular:

- Google user data is used only to provide the features you see in Enzo.
- It is not sold, not used for advertising, and not used to build user profiles for anyone else.
- Enzo does not use it to train or improve AI or machine-learning models.
- Enzo's developers do not read it. They never receive it.

Signing in uses a Google app registered by Enzo's developer, or one of your own if you set it up. Either way Google sends
the sign-in to your computer, and Enzo keeps it there. The developer gets no sign-in and none of your data. Google shows
the developer totals for the shared app, such as how many requests it made and how many people have signed in.

## Weather on Home

Home's Weather panel asks for your location only when you press Share your location. Enzo rounds it to about a
kilometre, keeps it in its settings folder, and sends those rounded coordinates to Open-Meteo (open-meteo.com) to get
the weather, at most every 30 minutes. Forget my location in the panel's menu deletes it.

## Phone notifications

If you turn on phone notifications, Enzo sends one of three fixed phrases (such as "Enzo has an update") to a
notification relay, never the content of your email, events or chats.

## Deleting your data

- `/logout google` (or Accounts, Google, Disconnect or Sign out in the web app) removes Enzo's Google tokens and asks
  Google to end Enzo's access. You can also remove Enzo at <https://myaccount.google.com/connections>.
- What Enzo read from Google for an answer stays with that chat, on your computer. Deleting a chat moves it to Enzo's
  trash, where you can bring it back. Delete forever (Settings > Deleted chats in the web app, or `/trash delete` and
  `/trash empty`) then removes for good: the chat's messages, its steps and approvals, its summaries, what Enzo kept
  from it to search, its long texts on disk, pictures no other chat shows, the prompts of pictures Enzo made in it,
  and the helpers and workflow runs that only that chat started, with their own chats. A helper or run still working
  stops first, after any step it already began.
- What stays after Delete forever: memories, people, goals, scheduled tasks, watches, ideas, tracked items, Home
  panels, Library files, privacy rules you set in it for every chat, what Enzo spent, a workflow run that a
  scheduled task started, a helper that another chat still uses, and pictures that anything that stays still names.
  Backups made before still hold the chat, and the database keeps deleted text on disk until it reuses the space.
- `/memory`, `/people` and the web app let you see and delete what Enzo remembers.
- Uninstalling Enzo and deleting its folders (`~/.local/share/enzo`, `~/.local/state/enzo`, `~/.config/enzo` and your
  files in `~/Enzo`) removes everything it stored.

## Changes and contact

Changes to this policy are published in this file, with the date above. Questions:
<https://github.com/Atishay8192261/Enzo/issues>.
