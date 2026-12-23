# ADR 0016 — One-line install, one `enzo` command, released from a tag

- **Status:** Accepted (2026-11-19). Atishay: publish to PyPI as `enzo-agent`, the command stays `enzo`;
  trusted publishing, no API token; the release speaks only for Enzo.
- **Issue:** #23. Amends ADR 0005 for installed copies (the database is bundled).
- **Spec:** §2 (a product people can run), §9.2 (a runtime with a startup check), §11.2

## Decision

1. **Install:**
   - `curl -fsSL https://github.com/Atishay8192261/Enzo/releases/latest/download/install.sh | sh` installs
     uv (Astral's official installer, a pinned version, run only if its SHA-256 matches the one
     install.sh pins) if it is missing or older than `UV_MIN_VERSION`, then runs
     `uv tool install --upgrade` for that release's version with `--constraints` set to the
     dependency versions the release was tested with (`enzo-constraints.txt`, exported from
     `uv.lock`). The script comes from the latest release, where the release stamps its version
     in, not from `main`, so a commit to `main` changes nothing users run until it is released.
     Updating uv's pin means updating both values.
   - Every package is checked by hash first (amended 2026-12-18, security review). `uv tool
     install` checks no hashes, so install.sh first downloads Enzo and every dependency into a
     throwaway environment with `uv pip install --require-hashes --no-build` against
     `enzo-requirements.txt` (the SHA-256 of every file in `uv.lock`, plus the release's own
     wheel), then installs with `--offline --no-build`: only those checked files, and no package's
     code runs while installing. A mismatch installs nothing. `enzo update`, the apps' update and
     `enzo deploy` take the same steps.
   - Or `uv tool install enzo-agent`.
   - uv brings Python 3.13. There is no sudo and no system packages; the same command updates.
2. **One command:**
   - `enzo` opens the terminal app, `enzo web` the browser app.
   - `enzo doctor` checks the installation and gives a fix for each problem; `enzo update` upgrades.
   - `enzo serve` runs the gateway in the foreground, for an always-on machine later.
3. **Everything bundled:**
   - **Database:** Postgres 16 + pgvector from `pixeltable-pgserver` 0.7.2 (Apache-2.0, maintained,
     wheels for macOS arm64/x64 and Linux x64/arm64). It listens on a Unix socket inside
     `~/.local/share/enzo/postgres`, never on a port. It starts with the gateway, and migrations run
     on every start. It takes no password, so its socket must stay where only the user reaches it:
     when the data folder's path is too long for a socket, pgserver moves the socket (and keeps its
     start lock) in its runtime folder, which falls back to the shared `/tmp`; Enzo points that
     folder at the user's own `$XDG_RUNTIME_DIR/enzo` or `<temp>/enzo-<uid>` (mode 0700, checked to
     be a real folder of theirs) before pgserver starts.
   - **Terminal app:** `bun build --compile`, one binary per platform. Every platform's OpenTUI
     native package is installed (pnpm `supportedArchitectures`), so all four cross-compile from one
     machine. macOS builds are ad-hoc signed on a macOS runner.
   - **Web app:** built into the package; the gateway serves it at `/` and accepts `/api/…` as the
     dev proxy does.
4. **Gateway lifecycle (the launcher):**
   - Opening an app starts the gateway detached if none is running. Each app registers its pid, and
     the last one to close stops the gateway and its database.
   - It only ever stops a gateway it started (that gateway writes its own pid file), never one a
     developer ran by hand.
   - A file lock keeps simultaneous opens and closes safe. Closing the terminal window (SIGHUP) or a
     kill (SIGTERM) still releases the gateway.
5. **Integrity:**
   - The release workflow writes each terminal binary's SHA-256 into the package (`_release.json`)
     before building it.
   - `enzo` downloads the binary for its own version from the GitHub release on first run, verifies
     the hash, and refuses a mismatch. So the PyPI package pins exactly which bytes run.
6. **Release (`.github/workflows/release.yml`):**
   - A tag `v<version>` matching `server/pyproject.toml` builds the terminal apps, the web app and
     the package.
   - It rehearses the install on Linux and macOS: install.sh, doctor, a verified download, and the
     launcher on the bundled database.
   - It then creates the GitHub release (binaries and install.sh) and publishes to PyPI from the
     `pypi` environment with trusted publishing (OIDC).
   - Pull requests that touch the release run everything except publishing.
7. **Hardening that came with it:**
   - The gateway answers only to local host names (DNS-rebinding defence) outside tests.
   - Enzo's data and state folders are owner-only (0700).

8. **Portable pgvector (amended 2026-11-30, PR #73's Linux install rehearsal):**
   - pixeltable-pgserver builds pgvector with its Makefile's default `-march=native`, so each
     wheel's `vector.so` needs the build machine's processor (AVX-512 in the Linux x64 0.7.2 wheel).
     Without it Postgres dies with SIGILL at `CREATE EXTENSION vector`: reproduced with
     `qemu-x86_64 -cpu EPYC` and `-cpu Nehalem`. macOS arm64 is spared (pgvector's Makefile drops the
     flag there), the rest is not.
   - The release builds pgvector 0.8.7 (tag commit pinned) per platform with `OPTFLAGS=""` against
     the exact locked pixeltable-pgserver (`==0.7.2` in `pyproject.toml`, installed by hash), Linux
     inside the pinned manylinux_2_28 image (no newer glibc than Postgres), macOS
     ad hoc signed. Each build must create the extension, compute a distance and
     search an HNSW index in a copy of the bundled Postgres; on Linux also under qemu on older CPUs
     (EPYC + Nehalem, cortex-a72), with the wheel's own library as the control that crashes there.
   - The builds go to the GitHub release; their SHA-256 into `_release.json` (`pgvector`).
   - Before the bundled server starts (`enzo.bundled_vector.ensure`, also for `enzo eval`,
     `enzo trace` and `enzo deploy`'s restore), Enzo puts the pinned build in place: downloaded once
     into `~/.local/share/enzo/pgvector/`, verified, copied next to the library, verified again,
     renamed over it (never written in place: uv hard-links installs to its cache).
   - When it cannot (offline first start, read-only install, a copy not built as a release, a
     different pixeltable-pgserver), the server is told `ALTER ROLE … SET enzo.pgvector = 'off'`:
     migration 0013 then makes `chunks` without vectors, search by meaning stays off (words only),
     and the wheel's own library is deleted where possible so nothing can load it. The next start
     tries again; once it works, `enzo.store.migrate` adds the extension and the column.
   - `enzo doctor` says which pgvector the database uses; the log has `database.pgvector`.

9. **A smaller terminal app (amended 2026-12-23):**
   - The release packs each terminal app with xz: 102.7 MB to 28.3 MB on a Mac, 134.1 MB to 41.4 MB
     on Linux x64. `_release.json` pins the packed file (checked before it is unpacked) and the
     binary inside it (checked again before it may run, and on every start). Unpacking takes about
     2 s, once per version, with Python's own `lzma`.
   - The Linux builds leave out OpenTUI's musl library (9 MB), which loads only with
     `OPENTUI_LIBC=musl`; Enzo has no musl build.
   - Once a version's terminal app is in place, those of earlier versions are deleted.
   - No Intel Mac builds: a package Enzo needs (`cryptography` 49 and later) has none, so Enzo
     cannot be installed there (Atishay, 2026-12-22: Intel Macs are not supported).

## Consequences

- A user needs only `curl` (or uv). First run downloads about 30 MB (the terminal app; about 40 MB
  on Linux) once per version.
- Windows is not supported yet; the installer says to use WSL.
- **Developers are unaffected:** `scripts/dev.sh` still uses a system Postgres and Bun from source.
  The migrations moved into the package (`server/src/enzo/migrations`), and `alembic.ini` points
  there.
- **Root:** when run as root, pgserver runs Postgres as a separate system user and opens every
  folder above the database to all local users so that user can reach it. So root's database lives
  in `/var/lib/enzo-db/<hash of the data folder>/postgres`, where the folders above hold nothing
  else, and not in the data folder (which would open `/root` and Enzo's data); one made there
  earlier is moved on the next start. Folders opened by an older Enzo stay open: close `/root`
  by hand (`chmod 700 /root`).
- **Your own Postgres (`ENZO_DATABASE_URL`):** Enzo does not start or fix it, so when it cannot be
  used, `enzo serve`, `ask`, `verify`, `eval`, `backup` and `restore` say why in one line (no such
  database, user refused, nothing answering, no pgvector) with the fix, never the password, and not
  a driver's traceback (`enzo.store.reach`). `enzo doctor` connects once to check it, and accepts a
  database without pgvector when its role or database says `enzo.pgvector = 'off'`.

## Update (2026-12-23): the gateway brings its database back

Killed or out of memory, Postgres stayed down: every request answered 500 until the user restarted Enzo by hand (run on
the real gateway). Now `bundled_db.Watch` looks every 2 s and starts it again on the same address, so the connection pool
goes on. Whether it runs is judged by pgserver's own check (a postgres process for this folder), so another program that
got the dead server's number does not count. One that cannot start (a full disk) is tried after 4 s, 8 s … up to a minute;
the log says so once, and the apps get a 503 in plain words instead of "internal error". The watch ends before the exit
hook that stops the server. Nothing else in Enzo stops the server while a gateway uses it: backup, restore, remove and
update work through connections, or after the gateway has stopped.
