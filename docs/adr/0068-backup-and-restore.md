# ADR 0068 — Backup and restore

- **Status:** Accepted (2026-12-07). EZ-02 in `docs/research/delegation-backlog-2026-12.md` (provisionally numbered
  0062 there; renumbered on landing).
- **Spec:** §11 (stored records persist), §12 (secrets only in the vault).
- **Builds on:** ADR 0005 (Postgres store), ADR 0009 (vault), ADR 0016 (bundled Postgres), ADR 0034 (`enzo deploy`
  copies data with `pg_dump`).

## Context

Enzo is local-first: chats, memory, goals, people and files exist only on the user's machine. A dead disk or a new
laptop loses them. `enzo deploy` already copies the database to another machine over ssh (`enzo.deploy.move`), but
there was no file the user could keep.

## Decisions

1. **One file: `enzo backup [--to DIR] [--keep N]`** writes `~/Enzo-backups/enzo-YYYY-MM-DD-HHMM.tar.gz` (a `-2`, `-3`
   … when the minute is taken: always one above the highest number taken, so a higher number is the newer backup),
   folder 0700 and file 0600. A drive that ignores modes (a FAT32 or exFAT stick mounted for everyone) still gets the
   backup, and the user is told anyone who can use that drive can read it. It holds:
   - the database, as a `pg_dump -Fc --no-owner --no-privileges` dump (`enzo.dump`), made with the same Postgres
     install as the server (`move.tool`: the bundled pgserver's binaries, or the system's beside
     `ENZO_DATABASE_URL`);
   - the Enzo folder (`~/Enzo`, `.enzo` bookkeeping included), skipping the backup folder when it lies inside; when
     the backup folder is the Enzo folder or holds it (`--to ~/Enzo`, `--to ~`), only the backups themselves are
     skipped;
   - the long results and pictures kept beside chats (`<data>/context`, `<data>/images`);
   - the user's own settings: playbooks (`skills/`), `about.md`, `feed.json`, `mcp-servers.json` (now: `CONFIG_PARTS`);
   - `backup.json`: format 1, the Enzo version, the migration head (read from `alembic_version`), the time, and each
     file's SHA-256 and size. The hash is of exactly the bytes tar read (a hashing reader), so a file changing during
     the backup can never make a backup that fails its own check.
   Regular files only: links, sockets and anything a link leads to stay out.
   - **One moment, while Enzo runs:** the files are listed before the dump and again after packing; if any changed
     (a Library item moved to the trash while its row was dumped), the backup is made again, up to three times, then
     refused ("kept changing"). What remains is a window of milliseconds between a file move and its row update.
   - **Each run writes its own part file** (`.enzo-backup-*.part`, from `mkstemp`) and publishes it with a hard link,
     which never replaces a file: two backups in the same minute get `-2`, never one shared file.
2. **Never keys or sign-ins.** The settings are an allowlist, so the vault (`vault.json`, `vault.key`), the account
   index (`connections.json`), `setup.json`, the install's id and the service and deploy records are never read. A
   setting on the list (each playbook too) is left out, and said, when the redactor (`enzo.redact`) finds a key shape
   in it. The browser
   profile (cookies), the search model and the Postgres folder stay out too. Every backup ends with "Accounts are not
   in the backup: sign in again after a restore."
   - **Deviation from the brief:** it listed `connections.json` (without keys) and `setup.json`. Restoring the account
     index without the keys would show accounts as connected that cannot answer, and restoring `setup.json` would skip
     the guided setup, which is exactly how a new machine signs in again. Both stay out.
3. **`--keep N`** removes the oldest backups in that folder beyond N, only files whose name has the form this command
   gives; `--keep 0` is refused (it would remove the one just made). The one just made always stays; the others go
   by modification time, then by the number in the name (FAT32 keeps times in two-second steps, so two backups in a
   minute can share one). Publishing and removing hold a lock on `.enzo-backup.lock` in the backup folder (a file, not
   the folder: SMB shares on macOS refuse folder locks; never in a backup), so a scheduled run and a manual run at
   once never each remove the other's backup.
4. **`enzo restore FILE [--replace]` checks everything before it changes anything:**
   - refused while a gateway answers on Enzo's port or the always-on service's port ("stop it first");
   - every entry name before any byte is written: no absolute path, no `..`, no backslash, nothing but regular files
     and folders, and only under `enzo.dump`, `backup.json`, `workspace/`, the allowlisted `data/` parts (`context`,
     `images`) and `config/` parts (so a substituted archive can never write the vault or the account index). Extraction then uses
     `tarfile`'s `filter="data"` as a second guard, into a temporary folder;
   - the manifest: its format, every listed file present with its SHA-256, no file it does not list;
   - the migration: one this Enzo does not know means a newer Enzo made it ("update first");
   - every place a file goes back to: a folder on the way that is a link (it would write outside), a file where a
     folder is needed, or a folder where the backup has a file, refuses the restore before the database is touched.
5. **Over an Enzo that holds anything** (any row in any of its tables: a fresh database has none but its migration;
   or a file the backup would replace), restore is refused unless `--replace`, which first backs up what is there
   and says where.
6. **The database load is one transaction.** `pg_restore` writes the dump out as SQL, then one `psql
   --single-transaction -v ON_ERROR_STOP=1` drops and recreates the `public` schema and runs it. A dump that fails
   partway leaves the old data exactly as it was. Dropping the schema (rather than `pg_restore --clean`) also removes
   tables newer migrations added, so an older backup loads cleanly; `alembic upgrade head` then runs, so an older
   backup works on a newer Enzo.
7. **Files are put back over their old copies; other files are left alone.** Settings and data files are written 0600,
   and the settings and data folders a restore makes are 0700, as Enzo makes them (found live: a new machine had none).
8. **Files first, then the database (2026-12-23).** Each file is written beside its place, then the database is loaded,
   then the files are moved over (one rename each). Before, files were copied over after the load: Enzo's own read-only
   `Goals.md` stopped every `--replace` for an ordinary user there, with the backup's database beside today's
   `Memory.md`; the next start read that file as the user's edits and forgot what it did not list. The Enzo folder's
   files keep their modes (`Memory.md` and `People.md` came back readable by everyone). `quiet.json` and `home.json`
   joined the settings. A restore says which day it brings back.
9. **A restore that is cut settles itself (2026-12-23).** A kill between the load and the last rename left the same
   mix as #8. So `restore.pending` in the settings folder is written first and locked while the restore runs: a token,
   then each file's place. The token goes into the database in the load's own transaction (the comment on schema
   `public`). At its end, or at the next start before anything reads `Memory.md`, `settle` compares the two: the token
   is there, so the files left are moved; it is not, so they are deleted. psql holds the lock too: while it still
   works after a kill, a start or another restore is refused. Files are synced before the load (a power cut). Restored
   modes keep read, write and run for the user, and read and run at most for others: never setuid, setgid or sticky.
   A record damaged since is dropped when the database never got its token; else the start stops and says what to do.

## Not done

- **Archives from someone else.** A restore loads the archive's database script as Enzo's own database role (on the
  bundled Postgres, a superuser), and its hashes only prove the archive is whole, not who made it. Restore only
  backups you made. Done in ADR 0086: a backup carries a mark only this computer's Enzo can make, and anything else needs `--trust`.

- Encrypted backups (a passphrase): the archive holds chats and memories in the clear, so the user keeps it somewhere
  private. The folder and file modes are owner-only.
- Scheduled backups: `enzo backup --keep N` can run from the user's own scheduler (cron, launchd).
- Restoring a single chat or file.

## Verification

- `server/tests/test_backup.py` against real Postgres and real folders: a round trip (chats, a memory, a goal, a
  Library file, a long result, a picture, a playbook, About you) into a wiped database and folders; no vault, account
  index, cookie or `fake_key()` value in any member or the raw file; a key-shaped setting left out and said; the
  backup folder never inside itself; `--keep` touches only its own names; restore refused over data, with
  `--replace` making a safety backup that itself restores; a changed byte, an added file, `../`, an absolute path, a
  link, an unknown top folder, a newer migration and a non-archive each refused with nothing changed; a dump that
  fails to load leaves the old data; refused while a gateway answers; the commands' words. Review fixes, each failing
  first: an Enzo with only an idea or only files is not empty; `config/connections.json`, `config/vault.json` and
  `data/browser/...` entries refused; a file for a folder, a folder for a file and a linked folder each refused with
  the database unchanged and no safety copy; backups kept in or above the Enzo folder still hold its files; two
  backups in one minute are two whole files; files changing during the dump make it try again, then refuse; a
  playbook with a key left out.
- Each guard mutated on purpose: every mutant killed (listed in the PR).
- Live: a bundled-Postgres install backed up, its data wiped, restored, and the gateway started on it.
