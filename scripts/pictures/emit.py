"""Print each picture as base64 lines in the log: this run's artifacts can't be fetched here."""

import base64
import sys
from pathlib import Path

for picture in sorted(Path(sys.argv[1]).glob("*.png")):
    data = base64.b64encode(picture.read_bytes()).decode()
    parts = [data[i : i + 3000] for i in range(0, len(data), 3000)]
    for n, part in enumerate(parts):
        print(f"PIC {picture.name} {n} {len(parts)} {part}")
