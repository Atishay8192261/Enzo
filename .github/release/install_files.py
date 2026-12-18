"""Write the two files install.sh downloads from a release, from server/uv.lock and the wheel:

- enzo-constraints.txt: the version of every dependency this release was tested with;
- enzo-requirements.txt: the same, each with the SHA-256 of its files, plus enzo-agent itself
  pinned to the SHA-256 of this wheel (the one published to PyPI). install.sh checks every
  download against it before anything is installed (`uv tool install` checks no hashes).

Fails when any requirement has no hash, or the wheel isn't this version's.
Usage: python install_files.py <version> <wheel> <out folder>
"""

import hashlib
import re
import subprocess
import sys
from pathlib import Path

version, wheel, out = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
if wheel.name != f"enzo_agent-{version}-py3-none-any.whl":
    sys.exit(f"{wheel.name} is not enzo-agent {version}'s wheel")


def export(*flags: str) -> str:
    argv = ["uv", "export", "--frozen", "--no-dev", "--no-emit-project", "--no-header"]
    argv += ["--format", "requirements.txt", *flags]
    done = subprocess.run(argv, cwd="server", capture_output=True, text=True, check=True)
    return done.stdout


def entries(text: str) -> list[str]:
    """One string per requirement: its lines joined, without comments."""
    joined = re.sub(r"\\\n\s*", " ", text)
    lines = (line.split("#", 1)[0].strip() for line in joined.splitlines())
    return [line for line in lines if line]


constraints = export("--no-hashes")
digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
requirements = export() + f"enzo-agent=={version} \\\n    --hash=sha256:{digest}\n"

pinned = entries(requirements)
unhashed = [entry for entry in pinned if "--hash=sha256:" not in entry]
if unhashed:
    sys.exit(f"requirements without a hash: {unhashed}")
unpinned = [entry for entry in pinned if "==" not in entry.split(" ", 1)[0]]
if unpinned:
    sys.exit(f"requirements without an exact version: {unpinned}")
if len(pinned) != len(entries(constraints)) + 1:
    sys.exit("enzo-requirements.txt and enzo-constraints.txt list different packages")

out.mkdir(parents=True, exist_ok=True)
(out / "enzo-constraints.txt").write_text(constraints, encoding="utf-8")
(out / "enzo-requirements.txt").write_text(requirements, encoding="utf-8")
print(f"{len(pinned)} requirements, every one pinned by SHA-256 (enzo-agent {digest[:12]}…)")
