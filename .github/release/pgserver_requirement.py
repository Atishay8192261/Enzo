"""Print the pip requirement for the exact pixeltable-pgserver in server/uv.lock, with its hashes.

pip then installs those bytes or nothing (``--require-hashes``), so Enzo's pgvector is built
against the very Postgres that users get. Usage: python pgserver_requirement.py server/uv.lock
"""

import re
import sys
import tomllib
from pathlib import Path

lock = tomllib.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
(package,) = [p for p in lock["package"] if p["name"] == "pixeltable-pgserver"]
pyproject = Path(sys.argv[1]).with_name("pyproject.toml").read_text(encoding="utf-8")
if f'"pixeltable-pgserver=={package["version"]}"' not in pyproject:
    sys.exit("server/pyproject.toml must pin pixeltable-pgserver to exactly the locked version")
hashes = [w["hash"] for w in package["wheels"]]
assert all(re.fullmatch(r"sha256:[0-9a-f]{64}", h) for h in hashes), hashes
print(f"pixeltable-pgserver=={package['version']} " + " ".join(f"--hash={h}" for h in hashes))
