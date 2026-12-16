"""Run `freefall` (`mcp` when no arguments) with the keys from the repo's .env, which it does not load itself."""

import os
import re
import sys
from pathlib import Path

from freefall.cli import main

ROOT = Path(__file__).resolve().parent.parent

for line in (ROOT / ".env").read_text(encoding="utf-8-sig").splitlines():
    match = re.match(r"\s*([^#\s=]+)\s*=\s*(.+?)\s*$", line)
    if match:
        os.environ.setdefault(match[1], match[2])

sys.exit(main(sys.argv[1:] or ["mcp"]))
