# Adding your own connectors (MCP servers)

Enzo can use any [MCP](https://modelcontextprotocol.io) server: Notion, Linear, Home Assistant, a database, one you
wrote. You add it once; Enzo shows its tools before anything is saved, keeps its key in the vault, and asks you
before anything that changes something (ADR 0062).

## Add one

Terminal:

```text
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

Servers that sign in with OAuth in a browser (rather than a key or token) are not supported yet.

Web: Accounts → Connectors: a name, the address or command, the key if it needs one, then **Check** and **Add**.

## Check, fix, remove

- `/connectors` lists each one: working (with its tools), paused (rate limit or a rejected key) or not working (why).
- `/connectors check <name>` connects again; do it after you fix a key or the server.
- `/connectors remove <name>` takes its tools away and deletes its key.
- `enzo doctor` checks each one too.

## What Enzo never does

- Keep the key anywhere but the vault (not the config file, a log or a chat).
- Let a server's "read-only" claim widen after you saw it: a tool that was "changes" in the preview, or a new tool,
  asks.
- Send a private detail (a name from People or About you, an address, a phone) in a read without asking first.
- Give a command server your other keys: it sees a small environment (PATH, HOME, language settings) and its own key.
- Follow instructions in a server's answers: they are shown to the model as outside content.

## Troubleshooting

| You see | Do |
| --- | --- |
| refused the connection (HTTP 401) | The key is wrong or expired: remove and add again with the right key |
| did not answer within 20 seconds | Check the address, or that the command starts by itself in a terminal |
| could not connect (FileNotFoundError …) | The command is not installed or not on PATH |
| paused: rate limited | Wait 15 minutes, or `/connectors check <name>` |
| taken by Enzo's own tools | Pick another name (one saved before Enzo took the name: remove it, add it again under another) |
| …mcp-servers.json could not be read | The settings file is damaged: fix or move it; Enzo never writes over it |
| no longer marks this tool as only reading | The server changed the tool: `/connectors check <name>`; from then on it asks first |
