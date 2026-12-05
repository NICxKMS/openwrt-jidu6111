#!/usr/bin/env python3
"""Generate the deterministic six-list screening corpus (no private data)."""
import hashlib
from pathlib import Path
import sys

root = Path(sys.argv[1])
root.mkdir(parents=True, exist_ok=False)
files = [(root / f"{i}.txt").open("w") for i in range(6)]
try:
    for n in range(356373):
        label = hashlib.sha256(str(n).encode()).hexdigest()[:16]
        line = f"||{label}.example.net^\n"
        files[n % 6].write(line)
        if n < 80392:
            files[(n + 1) % 6].write(line)
finally:
    for f in files:
        f.close()
