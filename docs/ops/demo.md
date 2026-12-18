# The hosted demo: `enzo demo`

A demo of Enzo that recruiters open with one link: each invited visitor gets their own private Enzo on one machine,
with your model key. Decisions: ADR 0103. For everyone else, the one-line install stays the way to run Enzo.

## What you need

- A Linux machine that stays on. Free: an Oracle Cloud "Always Free" Ampere A1 VM (2 OCPU, 12 GB memory as of
  2026-12; Oracle may reclaim an Always Free VM that stays idle for 7 days). About 400 MB of memory and 1 GB of disk
  per visitor who opened their link, plus 1 GB for Enzo.
- A model key with a **monthly spending limit** set in the provider's console (Anthropic: a workspace limit;
  OpenAI: a project limit). The demo uses it for every visitor.
- A free Tailscale account, for a public HTTPS address (Tailscale Funnel).

## Set up (on the machine)

```bash
curl -fsSL https://raw.githubusercontent.com/Atishay8192261/Enzo/main/install.sh | sh
curl -fsSL https://tailscale.com/install.sh | sh && sudo tailscale up
tailscale funnel --bg 8800          # prints the public address, e.g. https://demo.tail1234.ts.net
```

Keep the demo running with a systemd user service (`~/.config/systemd/user/enzo-demo.service`):

```ini
[Unit]
Description=Enzo hosted demo

[Service]
ExecStart=%h/.local/bin/enzo demo serve
Environment=ANTHROPIC_API_KEY=sk-ant-...
# or Environment=OPENAI_API_KEY=sk-...
KillMode=mixed
Restart=on-failure
UMask=0077

[Install]
WantedBy=default.target
```

```bash
chmod 600 ~/.config/systemd/user/enzo-demo.service   # it holds the key
systemctl --user daemon-reload && systemctl --user enable --now enzo-demo
loginctl enable-linger "$USER"                       # keeps it on after you log out
```

## Invite people

```bash
export ENZO_DEMO_URL=https://demo.tail1234.ts.net
enzo demo invite jane-acme      # prints Jane's link: send it to her
enzo demo list                  # every invite and its link
enzo demo revoke jane-acme      # her link stops working; her Enzo and its data are deleted
```

Names are lowercase letters, digits and dashes. The link signs the browser in for 30 days. Her Enzo starts the
first time she opens it (a few seconds) and keeps her chats until you revoke the invite.

## What a visitor can and can't do

- Can: chat, memory, files and documents in their own Enzo folder, reminders and schedules, web search and reading.
- Can't: connect accounts (Google, GitHub, other model accounts), add connectors, drive a browser or the desktop, run
  commands or code projects, make images or video. These answer "Not available in the demo" with the install link.
  A watch also never reads a page on the machine or its network (the cloud's metadata address included).

## Check it

- `systemctl --user status enzo-demo` · `journalctl --user -u enzo-demo` (`demo.start`, `demo.stop`,
  `demo.deleted` lines)
- `curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8800/` answers 403 (no invite)
- A visitor's own log: `~/.local/share/enzo/demo/visitors/NAME/state/`
