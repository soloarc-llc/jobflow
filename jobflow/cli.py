#!/usr/bin/env python3
"""
jobflow — job search pipeline.

  python -m jobflow fetch      pull new listings from configured boards
  python -m jobflow score      rank them against your profile
  python -m jobflow tailor     generate ATS resumes for the top matches
  python -m jobflow apply      open + autofill applications for review
  python -m jobflow status     where everything stands
  python -m jobflow log        mark an outcome (rejected/interview/offer)
  python -m jobflow run        fetch -> score -> tailor in one go
"""

import argparse
import json
import sys
from pathlib import Path

from . import aggregate, db, match, render, tailor

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "output"


def _load(path):
    with open(path) as f:
        return json.load(f)


def cmd_fetch(args):
    print("Fetching from configured boards...\n")
    aggregate.run(args.config)


def cmd_score(args):
    print("Scoring against your profile...\n")
    match.run(args.profile, limit=args.limit)


def cmd_tailor(args):
    master = _load(args.resume)
    db.init()
    made = 0
    with db.connect() as conn:
        jobs = db.queue(conn, status="scored", limit=args.limit,
                        min_score=args.min_score)
        if not jobs:
            print("Nothing queued. Run fetch + score first.")
            return
        for row in jobs:
            job = dict(row)
            slug = f"{job['company']}_{job['title']}".lower()
            slug = "".join(c if c.isalnum() else "_" for c in slug)[:60]
            folder = OUT / slug
            print(f"\n→ {job['company']} — {job['title']}  (score {job['match_score']})")
            try:
                data = tailor.tailor(master, job)
            except Exception as e:
                print(f"  ✗ tailoring failed: {e}")
                continue

            print(f"  mode: {data.get('_mode', 'unknown')}")
            if data.get("_warnings"):
                print("  ⚠ FABRICATION CHECK FLAGGED:")
                for w in data["_warnings"]:
                    print(f"      {w}")

            pdf = render.render_resume(data, folder / "resume.pdf")
            (folder / "tailored.json").write_text(json.dumps(data, indent=2))
            print(f"  resume → {pdf}")

            if args.cover:
                try:
                    letter = tailor.cover_letter(data, job)
                    cl = render.render_cover_letter(letter, data["contact"], job,
                                                    folder / "cover_letter.pdf")
                    print(f"  cover  → {cl}")
                except Exception as e:
                    print(f"  ✗ cover letter failed: {e}")

            if data.get("gaps"):
                print(f"  gaps: {'; '.join(data['gaps'][:3])}")
            if data.get("fit_notes"):
                print(f"  fit: {data['fit_notes']}")

            db.set_status(conn, job["id"], "tailored")
            made += 1
    print(f"\n{made} application package(s) ready in {OUT}")


def cmd_apply(args):
    from . import apply as applier
    profile = _load(args.profile)
    db.init()
    with db.connect() as conn:
        jobs = db.queue(conn, status="tailored", limit=args.limit)
        if not jobs:
            print("Nothing tailored yet. Run `tailor` first.")
            return
        for row in jobs:
            job = dict(row)
            slug = f"{job['company']}_{job['title']}".lower()
            slug = "".join(c if c.isalnum() else "_" for c in slug)[:60]
            folder = OUT / slug
            resume = folder / "resume.pdf"
            if not resume.exists():
                print(f"  ✗ no resume for {job['company']}, skipping")
                continue

            print(f"\n{'='*70}\n{job['company']} — {job['title']}\n{job['url']}\n{'='*70}")
            cover = folder / "cover_letter.pdf"
            report = applier.fill_application(
                job, profile.get("contact", profile), str(resume),
                str(cover) if cover.exists() else "", headless=args.headless)

            ans = input("  Did you submit it? [y/N/skip] ").strip().lower()
            if ans == "y":
                version = json.loads((folder / "tailored.json").read_text()).get("_version", "")
                db.record_application(conn, job["id"], str(resume), version,
                                      str(cover) if cover.exists() else "")
                print("  ✓ logged — this job will never resurface")
            elif ans == "skip":
                db.set_status(conn, job["id"], "skipped")
            else:
                db.set_status(conn, job["id"], "filled")


def cmd_status(args):
    db.init()
    with db.connect() as conn:
        s = db.stats(conn)
        print("\n  PIPELINE")
        for k, v in s.items():
            print(f"    {k.replace('_',' '):<18} {v}")

        print("\n  RECENT APPLICATIONS")
        rows = conn.execute(
            """SELECT j.company, j.title, a.applied_at, a.outcome
               FROM applications a JOIN jobs j ON j.id = a.job_id
               ORDER BY a.applied_at DESC LIMIT 15"""
        ).fetchall()
        if not rows:
            print("    none yet")
        for r in rows:
            print(f"    {r['applied_at'][:10]}  {r['company'][:18]:<18} "
                  f"{r['title'][:34]:<34} {r['outcome']}")

        print("\n  TOP UNAPPLIED MATCHES")
        for r in db.queue(conn, status="scored", limit=10):
            print(f"    {r['match_score']:>5}  {r['company'][:18]:<18} {r['title'][:40]}")
        print()


def cmd_log(args):
    db.init()
    with db.connect() as conn:
        rows = conn.execute(
            """SELECT DISTINCT j.company FROM jobs j
               JOIN applications a ON a.job_id = j.id
               WHERE j.company LIKE ?""",
            (f"%{args.company}%",),
        ).fetchall()
        companies = [r["company"] for r in rows]

        if not companies:
            print(f"No applications found matching '{args.company}'")
            return
        if len(companies) > 1:
            print(f"'{args.company}' matches {len(companies)} companies — be more specific:")
            for c in companies:
                print(f"    {c}")
            return

        company = companies[0]
        n = conn.execute(
            """UPDATE applications SET outcome = ?, outcome_at = datetime('now')
               WHERE job_id IN (SELECT id FROM jobs WHERE company = ?)""",
            (args.outcome, company),
        ).rowcount
        print(f"Updated {n} application(s) for {company} to '{args.outcome}'")


def cmd_run(args):
    cmd_fetch(args)
    print()
    cmd_score(args)
    print()
    cmd_tailor(args)


def main():
    p = argparse.ArgumentParser(prog="jobflow", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--config", default="config.yaml")
    p.add_argument("--profile", default="data/profile.json")
    p.add_argument("--resume", default="data/master_resume.json")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("fetch").set_defaults(fn=cmd_fetch)

    s = sub.add_parser("score"); s.add_argument("--limit", type=int, default=500)
    s.set_defaults(fn=cmd_score)

    t = sub.add_parser("tailor")
    t.add_argument("--limit", type=int, default=5)
    t.add_argument("--min-score", type=float, default=55)
    t.add_argument("--cover", action="store_true", help="also write a cover letter")
    t.set_defaults(fn=cmd_tailor)

    a = sub.add_parser("apply")
    a.add_argument("--limit", type=int, default=3)
    a.add_argument("--headless", action="store_true")
    a.set_defaults(fn=cmd_apply)

    sub.add_parser("status").set_defaults(fn=cmd_status)

    l = sub.add_parser("log")
    l.add_argument("company")
    l.add_argument("outcome", choices=["pending", "ghosted", "rejected", "interview", "offer"])
    l.set_defaults(fn=cmd_log)

    r = sub.add_parser("run")
    r.add_argument("--limit", type=int, default=5)
    r.add_argument("--min-score", type=float, default=55)
    r.add_argument("--cover", action="store_true")
    r.set_defaults(fn=cmd_run)

    args = p.parse_args()
    try:
        args.fn(args)
    except KeyboardInterrupt:
        print("\ninterrupted")
        sys.exit(1)


if __name__ == "__main__":
    main()
