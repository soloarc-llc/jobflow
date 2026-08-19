"""
Pull jobs from every configured board, dedup against what we've already seen,
and store the new ones.

Run this on a schedule (cron / GitHub Action). Jobs posted <24h get the best
response rates, so hourly or twice-daily beats a weekly bulk run.
"""

import sys
import time

import yaml

from . import db
from .sources import ats


def load_config(path: str = "config.yaml") -> dict:
    with open(path) as f:
        return yaml.safe_load(f)


def run(config_path: str = "config.yaml", verbose: bool = True) -> dict:
    cfg = load_config(config_path)
    db.init()

    filters = cfg.get("filters", {}) or {}
    title_include = [t.lower() for t in filters.get("title_include", [])]
    title_exclude = [t.lower() for t in filters.get("title_exclude", [])]
    require_remote = filters.get("require_remote", False)
    locations = [l.lower() for l in filters.get("locations", [])]

    seen = new = filtered = dup = 0
    errors = []

    with db.connect() as conn:
        for board in cfg.get("boards", []):
            src, slug = board["source"], board["slug"]
            name = board.get("name", "")
            try:
                jobs = ats.fetch(src, slug, name)
            except Exception as e:
                errors.append(f"{src}/{slug}: {type(e).__name__}: {e}")
                if verbose:
                    print(f"  ✗ {src}/{slug}: {e}", file=sys.stderr)
                continue

            board_new = 0
            for job in jobs:
                seen += 1
                title = job["title"].lower()

                if title_include and not any(k in title for k in title_include):
                    filtered += 1
                    continue
                if any(k in title for k in title_exclude):
                    filtered += 1
                    continue
                if require_remote and not job["remote"]:
                    filtered += 1
                    continue
                if locations and not job["remote"]:
                    loc = job.get("location", "").lower()
                    if not any(l in loc for l in locations):
                        filtered += 1
                        continue
                if db.is_blocked(conn, job["company"]):
                    filtered += 1
                    continue

                # The dedup guard: already applied => never resurface.
                if db.already_applied(conn, job["company"], job["title"], job.get("location", "")):
                    dup += 1
                    continue

                _, is_new = db.upsert_job(conn, job)
                if is_new:
                    new += 1
                    board_new += 1
                else:
                    dup += 1

            if verbose:
                print(f"  ✓ {src}/{slug:<22} {len(jobs):>4} listed  {board_new:>3} new")
            time.sleep(0.4)  # be polite to the APIs

    result = {"seen": seen, "new": new, "filtered": filtered,
              "duplicates": dup, "errors": errors}
    if verbose:
        print(f"\n{seen} listings scanned → {new} new, {dup} already known/applied, "
              f"{filtered} filtered out")
        if errors:
            print(f"{len(errors)} board(s) failed")
    return result
