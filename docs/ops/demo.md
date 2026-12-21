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
curl -fsSL https://github.com/Atishay8192261/Enzo/releases/latest/download/install.sh | sh
curl -fsSL https://tailscale.com/install.sh | sh && sudo tailscale up
tailscale funnel --bg 8800          # prints the public address, e.g. https://demo.tail1234.ts.net
```

Keep visitors' Enzos off the machine's network: web reads refuse private addresses, but a name can point
somewhere else a moment later. Run the demo as its own user (`sudo useradd -m enzo-demo`, then the install, the
service and the invites below as that user: `sudo -iu enzo-demo`) and block that user from private and metadata
addresses (Ubuntu, persisted with `netfilter-persistent`):

```bash
uid=$(id -u enzo-demo)
for net in 10.0.0.0/8 172.16.0.0/12 192.168.0.0/16 169.254.0.0/16 100.64.0.0/10; do
  sudo iptables -A OUTPUT -m owner --uid-owner "$uid" -d "$net" -j REJECT
done
sudo ip6tables -A OUTPUT -m owner --uid-owner "$uid" -d fc00::/7 -j REJECT
sudo ip6tables -A OUTPUT -m owner --uid-owner "$uid" -d fe80::/10 -j REJECT
```

Also: in the Oracle console, require IMDSv2 on the VM ("Instance metadata service: version 2 only"), and in
Tailscale's access controls tag the machine so it reaches no other device on your tailnet.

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
# Visitors' Enzos run commands: none of them gains privileges (no sudo, no setuid programs).
NoNewPrivileges=yes
LockPersonality=yes
RestrictRealtime=yes
RestrictSUIDSGID=yes
SystemCallArchitectures=native
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK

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
enzo demo list                  # every invite, its link and when it ends
enzo demo renew jane-acme       # her link works for another 14 days (same link)
enzo demo revoke jane-acme      # her link stops working; her Enzo and its data are deleted
```

An invite link works for 14 days. After that the link and her browser's cookie open nothing and her Enzo stops,
but her chats stay until you revoke the invite; `enzo demo renew` opens it again.

Names are lowercase letters, digits and dashes. The link signs the browser in until the invite ends. Her Enzo starts the
first time she opens it (a few seconds), stops after 30 minutes away and starts again on her next visit, and keeps
her chats until you revoke the invite. A revoked name can be invited again once its folders are deleted (within a
minute).

## Limits

- At most 12 visitors' Enzos run at once (about 400 MB each); the next sees "The demo is busy" until one stops.
- Per visitor: 16 requests open at once, 32 MB per request, 1 GB of folders (past it they can only read), 2 helpers
  at a time with 200k tokens each.

## What a visitor can and can't do

- Can: chat, memory, files and documents in their own Enzo folder, reminders and schedules, web search and reading.
- Can't: connect accounts (Google, GitHub, other model accounts), add connectors, drive a browser or the desktop, run
  commands or code projects, make images or video. These answer "Not available in the demo" with the install link.
  A watch also never reads a page on the machine or its network (the cloud's metadata address included).

## Check it

- `systemctl --user status enzo-demo` · `journalctl --user -u enzo-demo` (`demo.start`, `demo.stop`,
  `demo.deleted`, `demo.port_taken`, `demo.sweep_failed` lines)
- `curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8800/` answers 403 (no invite)
- A visitor's own log: `~/.local/share/enzo/demo/visitors/NAME/state/`
