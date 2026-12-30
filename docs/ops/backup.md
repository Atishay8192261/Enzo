# Backup and restore

Enzo keeps everything on your machine. A backup is one file you can keep somewhere safe (ADR 0068).

## Make a backup

```bash
enzo backup
```

- Writes `~/Enzo-backups/enzo-YYYY-MM-DD-HHMM.tar.gz` (only you can read it) and says what is in it and how big.
- `--to DIR`: put it somewhere else (an external disk, a synced folder).
- `--keep N`: keep only the newest N backups in that folder. Only files `enzo backup` named are removed.
- It works while Enzo is running.

Enzo also makes one by itself once a day while it runs, when something was said since the last. The last three are in
`~/Enzo-backups/automatic`, on this same drive: keep your own on another one. `ENZO_AUTO_BACKUP=off` turns this off.

**In it:** your chats and everything Enzo remembers (memories, goals, people, reminders and tasks, the Library, Ideas),
the Enzo folder (`~/Enzo`), long results and pictures kept with chats, your playbooks, About you, your own connectors'
settings, quiet hours, how you arranged Home (and the weather's place), and what the Feed has shown you.

**Never in it:** API keys, sign-ins, your saved website logins, the vault, the browser profile Enzo uses (its cookies).
A setting that looks like it holds a key is left out, and the backup says so. Sign in to your accounts again after a restore.

The file is not encrypted: it holds your chats in the clear. Keep it somewhere private. The backup is readable only by
you, except on a drive that cannot keep files private (a FAT32 or exFAT USB stick): there `enzo backup` says anyone who
can use the drive can read it.

## Restore

```bash
enzo stop
```

```bash
enzo restore ~/Enzo-backups/enzo-2026-12-07-0930.tar.gz
```

- Quit the apps and run `enzo stop` first: restore refuses while Enzo runs.
- The whole file is checked before anything changes: every file against its fingerprint, no file outside Enzo's
  folders, no file added. A changed or damaged backup is refused and nothing changes.
- Enzo marks each backup it makes, with a secret kept in your settings folder (`backup.key`, never in a backup). A
  backup without Enzo's mark on this computer (made before this was added, made on another computer, or changed) is
  refused before anything changes, with a warning and a non-zero exit. If you made it yourself and trust it, add
  `--trust`: `enzo restore FILE --trust`. Everything else is checked as usual. The database in a backup is loaded as
  it is, so only trust your own.
- On an Enzo that already holds anything (a chat, an idea, a file the backup would replace), it refuses unless you add
  `--replace`. Then it first backs up what is
  there and says where.
- A backup from an older Enzo is brought up to date. One from a newer Enzo is refused: run `enzo update` first.
- Files in the backup replace the same files here; other files are left alone. They are all written beside their places
  before the database changes, so a full disk or a stop halfway leaves everything as it was.
- A restore that is cut off (a kill, a power cut) leaves nothing half done: the next start finishes it, or drops its
  files when the database had not changed yet, and says which.
- Enzo is then as it was that day, and the restore says which: what you deleted or asked Enzo to forget since then is
  back.
- Then start Enzo (`enzo`) and sign in again (`/login`, or Accounts on the web).

## Going back a version

A newer Enzo changes the database, so an older one can't open it. Enzo makes a copy before it changes anything, in
`~/Enzo-backups/before-updates`. Quit the apps, install the older version, then put the newest copy back:

```bash
enzo stop
curl -fsSL https://github.com/Atishay8192261/Enzo/releases/download/v0.4.2/install.sh | sh
enzo restore --replace "$(ls -t ~/Enzo-backups/before-updates/*.tar.gz | head -1)"
```

What you did since the update is not in that copy. The restore backs it up first and says where.

**Back to 0.4.1,** which can't restore over a newer database, two things move out of its way first:

```bash
enzo stop
mv ~/.local/share/enzo/postgres ~/enzo-0.4.2-database
chmod u+w ~/Enzo/Goals.md
curl -fsSL https://github.com/Atishay8192261/Enzo/releases/download/v0.4.1/install.sh | sh
enzo restore --replace "$(ls -t ~/Enzo-backups/before-updates/*.tar.gz | head -1)"
```

`~/enzo-0.4.2-database` holds what you did on 0.4.2. Keep it until you are sure.

## Moving to a new computer

1. On the old one: `enzo backup --to /path/to/usb`.
2. On the new one: install Enzo (one line, see the README), then `enzo restore /path/to/usb/enzo-….tar.gz --trust`.
   A new computer has no key of Enzo's yet, so this first restore needs `--trust`. Backups made there after that
   restore without it.
3. Start `enzo`: the guided setup signs you in again.

To keep Enzo on an always-on machine instead, see `docs/ops/deploy.md` (`enzo deploy` copies your data over ssh).
