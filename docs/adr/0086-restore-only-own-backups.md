# ADR 0086 — Restore only backups this Enzo made, unless trusted

- **Status** — Accepted. Atishay decided on 2026-12-16 (R2-09): `enzo restore` takes a backup this Enzo made as it does
  today, and stops with a plain warning on anything else unless the user says `--trust`.
- **Spec** — §11 (stored records persist), §12 (secrets only in the vault).
- **Builds on** — ADR 0068 (backup and restore).

## Context

ADR 0068's restore proves an archive is whole (every file against its fingerprint, no stray names), not who made it.
The database in a backup is loaded as Enzo's own database role, and files go into the Enzo folder and settings. A
backup file from elsewhere could carry anything into both. ADR 0068 left this open ("Archives from someone else").

## Decisions

1. **A key, made once on this computer.** The first `enzo backup` makes 32 random bytes (`secrets.token_bytes`) in
   `<settings folder>/backup.key`, created exclusively with mode 0600 inside the settings folder, which is 0700
   (`private_dir`). Later backups reuse it. A key of the wrong size is refused, not replaced (replacing it would
   silently turn the user's older backups into foreign ones).
2. **The key never goes into a backup.** It is not one of the settings a backup is made from (the allowlist of ADR 0068),
   it is skipped by name as well, and a restore refuses a `config/backup.key` entry. (As a binary file it would also be
   left out by the key-shape check.) Restore never makes or changes the key.
3. **The mark.** `backup.json` gets a `mark`: HMAC-SHA256 (`hmac`, `hashlib`; nothing else is invented) with the key over
   the manifest without the mark, as JSON with sorted keys. The manifest holds the format, the Enzo version, the
   migration, the time and every member's SHA-256 and size (the dump included), so the mark covers the whole content:
   changing any byte of any member, or of the mark, fails it. It is compared with `hmac.compare_digest`.
4. **Checked before any change.** `restore` unpacks into a temporary folder and runs the whole-archive checks of ADR 0068
   (names, manifest, newer migration, every fingerprint); then, before the database or any folder is touched, it checks
   the mark. A backup with no mark, a mark that is not text, a wrong mark, or a mark from another computer's key
   fails with a warning that says what is at stake: Enzo cannot tell what is in the backup, a backup holds settings
   and a database that can run programs on this computer (a connector's command, the database's own code), so
   restoring someone else's is like running their program; restore it only if you made it yourself, with
   `enzo restore FILE --trust` (nothing was changed). The command exits 1.
5. **`--trust`** (`trust=True`) skips only the mark check. Every other check of ADR 0068 still runs, and `--replace`
   still decides whether an Enzo that already holds data is overwritten.
6. **Backups made before this change have no mark**, so they get the same warning; `--trust` restores them.
7. **A new computer is the expected `--trust` case**: it has no key yet, so the first restore needs `--trust`. The key is
   not copied over (that would put a secret into the very file meant to travel). The next `enzo backup` there makes its
   own key. `docs/ops/backup.md` says so.

## Not done

- A backup made on this computer after its settings folder was wiped (a reinstall that removes the key) needs `--trust`.
- The mark shows a backup was made by someone holding the key, not that its contents are good: a user who restores a
  backup they trust gets what is in it. `--trust` is the user's word for it.
- Encrypted backups stay as in ADR 0068.

## Verification

`server/tests/test_backup.py`, real Postgres and folders: an own backup carries a 64-character mark and restores as
before; the key is 32 bytes, 0600 in a 0700 folder, kept across backups, and is in no member, dump or raw archive bytes
of any backup; a `config/backup.key` entry is refused; a backup with no mark, a one-character-different mark, an empty
or non-text mark, a member changed with its fingerprint fixed (old mark kept), a backup re-marked with another key, and
a backup marked by another computer are each refused with the message, the database and every folder unchanged, and no
key made by looking; `--trust` restores each; `--trust` still refuses an added file; `enzo restore FILE` exits 1 with the
message and `--trust` exits 0.

Mutants, each run against `test_backup.py` and killed: skip the check; flag ignored (restore always checks); mark always
accepted; unmarked accepted; the mark over only `made_at`; the mark without the file list; key of 8 bytes; key file 0644;
the key added to the backup's parts with the exclusion removed; the command not passing `--trust` on.
