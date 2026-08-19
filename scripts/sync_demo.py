#!/usr/bin/env python3
"""
Copy jobflow/tailor_rules.py verbatim into docs/py/ so the GitHub Pages demo
runs the *actual* shipped tailoring engine (via Pyodide) instead of a
hand-written reimplementation that can silently drift from the real thing.

Run this after editing jobflow/tailor_rules.py, before publishing docs/.
"""

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "jobflow" / "tailor_rules.py"
DEST = ROOT / "docs" / "py" / "tailor_rules.py"


def main():
    DEST.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(SRC, DEST)
    print(f"synced {SRC.relative_to(ROOT)} -> {DEST.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
