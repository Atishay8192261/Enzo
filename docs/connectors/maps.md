# Google Maps connector: setup and operations

Design: ADR 0080. Enzo uses Google's **Maps Experience agent tools** (an MCP server) with your own
Google Maps Platform key. Docs read 2026-12-15.

## What Enzo can do with Google Maps

- Find places: hours, ratings, addresses and links.
- Work out routes and travel times by car, on foot, by bike or by transit, with up to 10 stops.
  Google's walking routes are in beta and may miss sidewalks or paths; Google asks that this be
  said with them, and its note is in what the model reads.
- Look up the weather and air quality anywhere.
- Resolve place names and Google Maps links.

Every one of these is a read, so none of them asks first. What you ask about (a place, an
address) still goes through Enzo's privacy check like a web search.

**Nothing from Google Maps is kept.** Google's terms forbid storing Maps content. Enzo uses a
result only for the reply it answers. The chat, its logs and backups keep only a note naming the
sources. Ask again later and Enzo looks it up again. Each reply that used Maps lists its
sources right under it ("Google Maps: …", with links). While a reply is being written from
Maps results, Enzo asks Claude and OpenAI not to keep that request in their prompt cache (those
steps cost a little more). Grok, Kimi and Gemini offer no such option.

## Setup

1. In the Google Cloud console, pick or create a project and switch **billing** on for it.
2. Turn on **Maps Experience agent tools** for the project:
   <https://console.cloud.google.com/apis/library/mapstools.googleapis.com>
3. Make an API key under **APIs & Services → Credentials**. Restrict it to *Maps Experience
   agent tools* (Google recommends restricting keys).
4. Connect it with `/login maps` in the terminal app (hidden prompt), or **Settings → Accounts →
   Google Maps** on the web. Enzo checks the key with a free name lookup first, then keeps it in
   your keychain (or the encrypted vault). It never appears in chats or logs.
5. The Maps tools appear right away. Disconnecting (`/logout maps`) removes them.

If the check says Google refused the key, the service is off for the project, the key is
restricted to other APIs, or billing is off.

## Cost

Enzo only makes calls Google bills as **Essentials**: 10,000 free calls a month per kind
(Google's usage and billing page, read 2026-12-15). Name lookups are free. Options Google bills
as **Pro** are never offered to the model:

- extra place details;
- more than five places at once;
- traffic-aware routes;
- more than 10 stops;
- pollen;
- searching along a route.

Set a budget alert in the Cloud console if you want one.

## When something goes wrong

- **"Google Maps rejected the sign-in or token"**: Google said the key is not valid. Maps
  actions stop until you run `/login maps` again with a working key.
- **Rate limited**: Maps actions pause for 15 minutes, then work again.
- `/connections` (or **Settings → Accounts**) shows whether Maps is connected; `/check maps`
  checks the key again.
