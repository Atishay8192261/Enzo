"""A stand-in for the sign's helper process (#87): ``python fake_overlay.py MODE LOG``. It writes
each command it gets to LOG, then answers ``ok`` (MODE ok), never answers (hang) or exits (die)."""

import sys
import time
from pathlib import Path

mode, log = sys.argv[1], Path(sys.argv[2])
if mode == "die":
    sys.exit(1)
for line in sys.stdin:
    with log.open("a", encoding="utf-8") as f:
        f.write(line)
    if mode == "hang":
        time.sleep(60)
    sys.stdout.write("ok\n")
    sys.stdout.flush()
