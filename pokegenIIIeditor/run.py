#!/usr/bin/env python3
"""Launcher: python3 run.py [--project PATH] [--port 8000] [--open]"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from pokegenIIIeditor.__main__ import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
