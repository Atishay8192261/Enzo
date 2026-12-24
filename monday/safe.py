"""Nothing a test does may land among the person's own backups in ~/Enzo-backups."""

import os
from pathlib import Path

#: In the environment of every Enzo a test starts. The daily backup runs as a process of its own,
#: which no change made inside the test's Enzo reaches: only this stops it.
OFF = {"ENZO_UPDATE_CHECK": "off", "ENZO_AUTO_BACKUP": "off"}


def their_backups() -> set[tuple[str, int]]:
    """Every file in the person's own folder, and when it was written."""
    found = set()
    for folder, _, names in os.walk(Path.home() / "Enzo-backups"):
        for name in names:
            path = Path(folder) / name
            if path.exists():
                found.add((str(path), path.stat().st_mtime_ns))
    return found
