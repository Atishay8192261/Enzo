# ADR 0075 — Scriptable `enzo ask`

- **Status** — Accepted.
- **Spec** — §10.2, §12.2–12.3. Backlog EZ-14.

Scripts and other agents can ask Enzo one question from the shell. The command uses the regular
gateway and stores the turn in a normal chat. It writes the finished reply to stdout. With `--json`,
stdout holds a single object with `reply`, `chat_id`, `model`, `cost_usd`, `status`,
`approvals`, `plan`, `files`, and `unchecked` (prices nothing Enzo read; ADR 0079, also printed to
stderr in text mode). `plan: true` means at least one
model call used a ChatGPT subscription. `cost_usd` only covers metered calls. Gateway startup
messages go to stderr. Output before a chat opens has a null `chat_id`.

`files` carries the same attachments as the chat apps (ADR 0038). Each entry has the name,
workspace-relative `path`, display `location`, byte count, and media type. A script can use
that path with `GET /files/{path}` on the same gateway and with the same authentication.
The list is empty while an approval is pending or when no files were attached.

`--chat ID` selects a chat. `--continue` or `-c` selects the last active ordinary chat with user
history. Piped UTF-8 text is appended to the prompt. The byte limit is 100 KiB, and a larger pipe
is refused before the gateway opens a chat.
Use `--no-stdin` when the parent process keeps the input pipe open.

When the gateway requires a token, the CLI checks ownership of the listening process before
connecting. It connects directly to the loopback address, including for a configured SSH tunnel.

Gated actions leave a durable card with the exact action in Enzo. An `ask` turn ignores session
approval rules, including when resumed from the app. Its cards accept an individual decision.
The script exits and the user can continue the turn in the app.

| Exit | Result |
| --- | --- |
| 0 | Reply finished |
| 1 | Request or reply failed |
| 2 | Model account needs to be connected |
| 3 | Approval requested |
| 4 | Stopped or rate limited |
