# Releasing Enzo

Releases are cut from a tag. Design: ADR 0016.

## One-time setup (PyPI trusted publishing)

On PyPI, add a **pending trusted publisher** for the project `enzo-agent`: Your account → Publishing →
"Add a new pending publisher" → GitHub. Use exactly these values:

| Field | Value |
| --- | --- |
| PyPI Project Name | `enzo-agent` |
| Owner | `Atishay8192261` |
| Repository name | `Enzo` |
| Workflow name | `release.yml` |
| Environment name | `pypi` |

There is no API token anywhere: PyPI trusts this workflow's GitHub identity (OIDC). On GitHub,
the `pypi` environment is created on the first release. To approve each publish by hand, add a
"Required reviewers" rule under Settings → Environments → `pypi`.

## One-time setup (Enzo's Google sign-in)

The release carries one Google app so users connect Google in one click (ADR 0112). Its two values are secrets of the
GitHub environment `release`. **Make the environment, with its rules, before the first tag**: GitHub creates a missing
one by itself, with no rules. Allowed: tags matching `v*` only, and a tag rule lets only Atishay,
or Claude for him, push those. No required reviewer, so that Claude can release when he asks (his decision,
2026-12-22). Where the values come from and how to change them: [google-verification.md](google-verification.md).
Without them, or when Google does not accept them, the release stops before anything is published.

## Cutting a release

1. In a normal PR, set `version` in `server/pyproject.toml` (for example `0.2.0`), run `uv lock`, write what is
   new in `docs/releases/<version>.md` (the release notes add it under the install lines), and merge it.
2. Tag that commit on `main` and push the tag. The tag is the last stop: everything after it runs by itself. Claude
   pushes one only when Atishay asked for that release.

   ```bash
   git tag v0.2.0 origin/main && git push origin v0.2.0
   ```

3. The **Release** workflow runs:
   - It checks that the tag matches the version.
   - It builds the three terminal apps (Apple silicon, Linux x64 and arm64; smoke-tested, signed on the
     Mac, packed with xz), the web app and the package.
   - The package job checks Enzo's Google sign-in with Google, then puts it in the package, from the `release`
     environment (ADR 0112). A missing or refused one stops the release.
   - It builds pgvector for the bundled Postgres on each platform without processor-specific flags,
     and checks it there (on Linux also under qemu on older CPUs). See ADR 0016 decision 8.
   - It downloads the search-by-meaning model archive (all-MiniLM-L6-v2, ADR 0030) from its source
     and checks the archive and each file Enzo keeps against the pinned SHA-256
     (`.github/release/fetch_model.py`). Enzo downloads it from the release first (ADR 0048).
   - It rehearses the install on Linux and macOS, including the model download from a mirror.
   - It creates the GitHub release with the binaries, the model and `install.sh`, not yet marked
     latest, then publishes to PyPI.
   - It waits until PyPI's index serves the new version (up to 10 minutes), installs it with the
     release's own `install.sh` as a new user would, and only then marks the release latest. Until
     then `releases/latest/download/install.sh` still gives the previous release, which PyPI already
     serves, so new installs never land in the gap between the two. If this job fails, the release
     stays published but not latest: fix the cause and re-run the job.

If any step fails, nothing is published after it. Fix it, delete the tag, and tag again. A version
that reached PyPI can never be uploaded again: release the next version instead.

## Checking a release

```bash
curl -fsSL https://github.com/Atishay8192261/Enzo/releases/latest/download/install.sh | sh
```

```bash
enzo doctor && enzo
```

The first `enzo` opens the guided setup (ADR 0048); `enzo setup` runs it again. On an Apple Silicon
Mac, `install.sh` installs Enzo on a native arm64 Python (#84): `enzo doctor` shows `darwin-arm64`.

## Rehearsing without publishing

Every PR that touches the release (the workflow, `install.sh`, the launcher, the terminal app) runs
the build and install rehearsal. To try a wheel by hand, point the installer at it and serve the
terminal-app builds (and the model archive) from a folder laid out like the release
(`v<version>/enzo-tui-<platform>.xz`, `v<version>/enzo-model-…tar.gz`):

```bash
ENZO_PACKAGE=dist/python/enzo_agent-0.1.0-py3-none-any.whl sh install.sh
```

```bash
ENZO_RELEASE_BASE=http://127.0.0.1:8899 enzo
```

## Updating the bundled Postgres or pgvector

`pixeltable-pgserver` is pinned exactly in `server/pyproject.toml`: Enzo's pgvector builds are made
for that one. To move to a newer one, bump the pin and `uv lock`; if it bundles another pgvector,
update `PGVECTOR_VERSION` and `PGVECTOR_COMMIT` in `.github/release/build_pgvector.sh`
(`git ls-remote https://github.com/pgvector/pgvector refs/tags/v<version>`). The release fails
loudly if they disagree. Check one build by hand (as a normal user):

```bash
python3 .github/release/check_pgvector.py --lib vector.so --cpu Nehalem
```
