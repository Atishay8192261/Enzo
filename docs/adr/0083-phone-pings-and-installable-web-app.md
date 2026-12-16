# ADR 0083 — Phone pings through ntfy, with no content, and an installable web app

- **Status** — Accepted. Atishay decided on 2026-12-16 that the phone gets **only a content-free ping** (EZ-20): "Enzo
  has a reminder" or "An approval is waiting". Nothing private reaches the relay. The web app becomes installable.
- **Spec** — §8 (proactive work), §11 (privacy), §12.5 (what leaves the computer).
- **Builds on** — ADR 0057 (Telegram removed: Enzo could no longer reach the phone), 0071 (quiet hours), 0009 (the
  vault), 0067 (the web app).

## Context

Since Telegram was removed, Enzo reaches the user only through a desktop notification or an open app. A reminder set
for 15:00 is missed when the user is away from the computer. [ntfy](https://github.com/binwiederhier/ntfy) is open
source, has iOS and Android apps, and takes a plain HTTP POST to a topic. Anyone who knows the topic can read what is
posted to it, and the public relay `ntfy.sh` sees every message's text.

## Decisions

1. **Off until the user turns it on.** `/phone on` (or `PUT /phone`) makes a random topic of 32 characters
   (`secrets.token_urlsafe(24)`) and keeps it in the vault, like a key (ADR 0009): it is the only thing that lets
   someone read the pings. The answer says how to subscribe: install the ntfy app, add the topic (or open the
   subscribe link). `/phone off` deletes the topic. Without a vault, turning it on is refused.
2. **The relay.** `https://ntfy.sh` by default; `/phone on <server>` uses the user's own ntfy server. A server must be
   `https://`, except `http://` to this computer (`localhost`, `127.0.0.1`, `::1`). It is kept in
   `~/.config/enzo/phone.json` (`{"server": …}`) with no secret, and backups include it.
3. **Nothing private is sent, ever.** A ping's text is one of three fixed phrases, chosen in code from the kind of
   notification, never from its words:
   - a reminder: "Enzo has a reminder";
   - a helper or workflow waiting for the user's approval: "An approval is waiting";
   - any other report (a task, a watch, a workflow's end, the brief, the note after quiet hours): "Enzo has an update".

   The title is "Enzo". The user opens Enzo to see what it is. A test proves that no word of the notification's own
   title or body reaches the relay.
4. **Same rules as the desktop.** Reports wait out quiet hours (ADR 0071), and the note when they end pings once.
   Reminders ping at any time, as they notify at any time. A card in the middle of a browser or desktop task stays a
   notification on this computer only (#87): the user acts on it there.
5. **No flood.** The same phrase is not sent again within 2 minutes: five reports in a burst are one ping.
6. **Failures are quiet.** A relay that is down or slow (10 seconds) is logged without the topic or the server's
   address, and the desktop notification still shows.
7. **`/phone test`** (`POST /phone/test`) sends "Enzo test ping", so the user can check the subscription.
8. **Installable web app.** The web app gets a manifest (`manifest.webmanifest`: name, icons, `display: standalone`, the
   theme colour) and a service worker that only takes over the page. It caches nothing and never touches a request,
   so no chat or file is stored by it. A phone opens the web app over the network the user set up (Tailscale, ADR
   0057 notes) and adds it to the home screen.

## Not built

- **Full text to a self-hosted server:** Atishay chose content-free pings for every relay. A later option could send
  text to the user's own server only.
- **Web push (VAPID) without ntfy:** it needs HTTPS to the gateway from the phone, which most setups do not have.
- **Offline web app:** caching chats on the phone is a privacy question of its own.
