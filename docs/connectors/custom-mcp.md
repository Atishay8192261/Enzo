# Adding your own connectors (MCP servers)

Enzo can use any [MCP](https://modelcontextprotocol.io) server: Notion, Linear, Home Assistant, a database, one you
wrote. You add it once; Enzo shows its tools before anything is saved, keeps its key in the vault, and asks you
before anything that changes something (ADR 0062).

## Add one

Terminal:

```text
/connectors add linear https://mcp.linear.app/mcp --sign-in
/connectors add notes https://notes.example.com/mcp --key
/connectors add files npx -y @modelcontextprotocol/server-filesystem /Users/me/Notes
/connectors add tracker https://tracker.example.com/mcp --key --header X-Api-Key
/connectors add db --key --env DB_TOKEN uvx some-db-mcp
```

- For a command, put Enzo's options (`--key`, `--env`) before it: every word after the command is the command's own.
- Quote a path or argument with spaces: `/connectors add fs node "/Users/me/My Notes/server.js"` (also in the web form).
  An address is taken as typed (an apostrophe in it is fine). In a command's arguments, quotes group words as
  usual, an address there included.
- A command that needs a key needs `--env NAME`: the variable it reads the key from.
- `--key` asks for the key in a hidden prompt (it is never drawn or kept in the chat).
- A URL must be `https://` (plain `http://` only for a server on this computer).
- A key goes as `Authorization: Bearer <key>` unless you name a header (`--header`); a command gets it in the
  variable you name (`--env`).
- Enzo connects and lists the tools: ✎ changes something (asks you each time), · only reads. Pick
  "Yes, add …" or "No".

## Sign in instead of a key (ADR 0098)

Many hosted servers want you to sign in, not paste a key. Add a URL with `--sign-in` (web: tick **Sign in to it
instead of using a key**, then **Sign in**). Enzo opens the server's page in your browser (or shows the link to
copy); once you allow it, Enzo lists the tools and you confirm the reads as usual.

- Only for a URL, and instead of a key or header. A server that answers "sign in" to a plain add says so.
- Enzo registers itself with the server on its own. A server that cannot do that says "needs a client registered by
  hand; use a key for now".
- The sign-in (tokens) lives in the vault entry `connector:<name>`, not in `mcp-servers.json`. Enzo refreshes it by
  itself and keeps the new one.
- If the server stops accepting it (you revoked Enzo's access, or the refresh is refused), the connector pauses with
  "sign in again". `/connectors check <name>` (web: **Sign in again**) signs in again. A check of one that was only out
  of reach doesn't ask for a new sign-in.
- Enzo never opens a browser by itself in the background.

Web: Settings → Connections → Connectors: a name, the address or command, the key if it needs one (or Sign in), then
**Check** (or **Sign in**) and **Add**.

## Popular services in one click (#230 D13)

**Notion**, **Linear**, **Atlassian** (Jira and Confluence), **Sentry**, **Todoist** and **Stripe** (reading only) need
nothing but your account there.

- Web: Settings → Connections → **Connect**. The service's sign-in page opens in a new tab. If your browser opened no
  tab, paste the link Enzo shows.
- Terminal: the name is enough, for example `/connectors add notion`.

That is all: once you signed in, it is connected, also when you closed Enzo's window meanwhile (ADR 0120). Enzo then
says how many tools it has. What the service marks as only reading runs by itself; everything else asks you first. A
service already added drops off the web list. **Cancel** (Esc in the terminal) ends a sign-in that waits. A service at
any other address shows its tools first, and you press **Add**.

The addresses are in `clients/chat/src/popular.json`. `scripts/check_sign_ins.py` tries each one as far as it goes
without an account: it registers Enzo there and opens the sign-in page once. A service goes on the list only after that
passes.

### Services Enzo only reads (ADR 0115)

At these addresses Enzo keeps to a short list of the service's tools, whether you **sign in** or **paste a key**. The
others are not listed, and Enzo refuses to call them even by name, whatever name you gave the connector. A tool the
service adds later is blocked too.

- **Stripe** (`https://mcp.stripe.com`): reading and searching only. No refunds, charges, payment links or transfers. Start
  with a sandbox, which you pick on Stripe's sign-in page. Stripe ends every sign-in after 14 days. Then press **Sign in
  again**, or run `/connectors check stripe`.
- **Hugging Face** (`https://huggingface.co/mcp?login`): searching and reading the Hub only. No Jobs or Sandboxes (they cost
  money), no repository changes, and no Spaces (they run other people's code).

**A program you run on your own computer gets no list.** That is a connector added as a command, such as `mcp-remote` or
Stripe's local package: Enzo can't see which service is behind it. It can offer every tool, the ones that send money
included. Each one that changes something still asks you on a card first, so read the card before you say yes.

Hugging Face has no button yet. It is `hidden` in `popular.json` until one real sign-in has shown its tools' real names
and which of them only read.

These cannot be on it today (their docs, read 2026-12-23):

- **Slack:** its server has no automatic registration, and only Marketplace or internal apps may use it.
- **Asana:** every app must be registered by hand, with a client secret.
- **Canva:** an app must be made in its Developer Portal first.
- **Figma:** only the apps in its own catalog may connect.
- **Vercel:** Enzo needs a public client id document, or Vercel's review.

## Check, fix, remove

- `/connectors` lists each one: working (with its tools), paused (rate limit or a rejected key) or not working (why).
- `/connectors check <name>` connects again; do it after you fix a key or the server.
- `/connectors remove <name>` takes its tools away and deletes its key.
- `/connectors off <name> <tool>` turns one tool off: Enzo never sees or uses it, even after a
  restart. `/connectors on <name> <tool>` turns it back on. Removing and adding the server again
  starts with every tool on.
- `enzo doctor` checks each one too.

## What Enzo never does

- Keep the key anywhere but the vault (not the config file, a log or a chat).
- Let a server's "read-only" claim widen after you saw it: a tool that was "changes" in the preview, or a new tool,
  asks.
- Send a private detail (a name from People or About you, an address, a phone) in a read without asking first.
- Give a command server your other keys: it sees a small environment (PATH, HOME, language settings) and its own key.
- Run a command server in your Enzo folder: it runs in its own private folder (`~/.local/state/enzo/connectors`), so
  a file Enzo wrote can't change what it runs. Give a script by its full path.
- Follow instructions in a server's answers: they are shown to the model as outside content.

## Troubleshooting

| You see | Do |
| --- | --- |
| refused the connection (HTTP 401) | The key is wrong or expired: remove and add again with the right key |
| This server asks you to sign in | Add it again with `--sign-in` (web: Sign in) |
| sign in again: /connectors check … | The sign-in ran out: run that command |
| did not answer within 20 seconds | Check the address, or that the command starts by itself in a terminal |
| could not connect (FileNotFoundError …) | The command is not installed or not on PATH |
| paused: rate limited | Wait 15 minutes, or `/connectors check <name>` |
| taken by Enzo's own tools | Pick another name (one saved before Enzo took the name: remove it, add it again under another) |
| …mcp-servers.json could not be read | The settings file is damaged: fix or move it; Enzo never writes over it |
| no longer marks this tool as only reading | The server changed the tool: `/connectors check <name>`; from then on it asks first |
