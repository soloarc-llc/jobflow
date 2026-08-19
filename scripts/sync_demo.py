#!/usr/bin/env python3
"""
Copy the pure-logic parts of the jobflow package verbatim into docs/py/ so
the GitHub Pages app runs the *actual* shipped code (via Pyodide) for every
correctness-sensitive decision — scoring, dedup keys, tailoring, ATS parsing
— instead of a hand-written JS reimplementation that can silently drift from
the real thing.

Files are copied unmodified into a real docs/py/jobflow/ package (not
flattened) so relative imports like `match.py`'s `from . import db` resolve
exactly as they do in the real package.

Run this after editing any of the files below, before publishing docs/.
"""

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEST_ROOT = ROOT / "docs" / "py"

# Only the pure-logic subset the browser app needs. db.py is included for its
# pure helpers (make_dedup_key, norm_title) even though its sqlite-backed
# functions are never called in-browser — Pyodide ships sqlite3, so the
# module-level `import sqlite3` still succeeds.
FILES = [
    "jobflow/__init__.py",
    "jobflow/db.py",
    "jobflow/match.py",
    "jobflow/tailor_rules.py",
    "jobflow/sources/__init__.py",
    "jobflow/sources/ats.py",
]


def main():
    for rel in FILES:
        src = ROOT / rel
        dest = DEST_ROOT / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
        print(f"synced {rel}")


if __name__ == "__main__":
    main()
