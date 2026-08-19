"""
SQLite store for jobs and applications.

The whole point of this module: never apply to the same job twice.
Dedup key = sha1(normalized_company + normalized_title + normalized_location).
We also keep the raw source URL/id so re-postings of the identical req are caught.
"""

import hashlib
import json
import re
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "jobflow.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    dedup_key         TEXT UNIQUE NOT NULL,
    source            TEXT NOT NULL,          -- greenhouse | lever | ashby | workable
    source_job_id     TEXT,
    company           TEXT NOT NULL,
    title             TEXT NOT NULL,
    location          TEXT,
    remote            INTEGER DEFAULT 0,
    url               TEXT NOT NULL,
    description       TEXT,
    posted_at         TEXT,
    first_seen        TEXT NOT NULL,
    last_seen         TEXT NOT NULL,
    match_score       REAL,
    match_reasons     TEXT,                   -- JSON
    status            TEXT NOT NULL DEFAULT 'new'
        -- new | scored | skipped | tailored | filled | applied | rejected | interview | offer
);

CREATE TABLE IF NOT EXISTS applications (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id            INTEGER NOT NULL REFERENCES jobs(id),
    applied_at        TEXT,
    resume_path       TEXT,
    cover_letter_path TEXT,
    resume_version    TEXT,                   -- hash of the tailored resume JSON
    submitted_by      TEXT DEFAULT 'human',   -- human | auto
    outcome           TEXT DEFAULT 'pending', -- pending | ghosted | rejected | interview | offer
    outcome_at        TEXT,
    notes             TEXT,
    UNIQUE(job_id)
);

CREATE TABLE IF NOT EXISTS companies_blocked (
    company           TEXT PRIMARY KEY,
    reason            TEXT,
    added_at          TEXT
);

CREATE INDEX IF NOT EXISTS idx_jobs_status  ON jobs(status);
CREATE INDEX IF NOT EXISTS idx_jobs_company ON jobs(company);
CREATE INDEX IF NOT EXISTS idx_jobs_score   ON jobs(match_score DESC);
"""

_WS = re.compile(r"\s+")
_NOISE = re.compile(r"[^a-z0-9 ]+")
# Strip seniority/req-number noise so "Senior SWE (Remote) - R12345" == "senior swe"
_TITLE_NOISE = re.compile(
    r"\b(remote|hybrid|onsite|on-site|full[- ]?time|part[- ]?time|contract|"
    r"req\s*#?\d+|r\d{4,}|job\s*id\s*\d+|\d{4,})\b"
)


def _norm(s: str) -> str:
    if not s:
        return ""
    s = _NOISE.sub(" ", s.lower())
    return _WS.sub(" ", s).strip()


def norm_title(title: str) -> str:
    t = _norm(title)
    t = _TITLE_NOISE.sub(" ", t)
    return _WS.sub(" ", t).strip()


def make_dedup_key(company: str, title: str, location: str = "") -> str:
    raw = f"{_norm(company)}|{norm_title(title)}|{_norm(location)[:40]}"
    return hashlib.sha1(raw.encode()).hexdigest()


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


@contextmanager
def connect(db_path: Path = DB_PATH):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init(db_path: Path = DB_PATH):
    with connect(db_path) as conn:
        conn.executescript(SCHEMA)


def upsert_job(conn, job: dict) -> tuple[int, bool]:
    """
    Insert a job if unseen. Returns (job_id, is_new).
    If already present, just bumps last_seen — never resets status,
    so an applied job stays applied.
    """
    key = make_dedup_key(job["company"], job["title"], job.get("location", ""))
    ts = now()
    cur = conn.execute("SELECT id FROM jobs WHERE dedup_key = ?", (key,))
    row = cur.fetchone()
    if row:
        conn.execute("UPDATE jobs SET last_seen = ? WHERE id = ?", (ts, row["id"]))
        return row["id"], False

    cur = conn.execute(
        """INSERT INTO jobs
           (dedup_key, source, source_job_id, company, title, location, remote,
            url, description, posted_at, first_seen, last_seen, status)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'new')""",
        (
            key,
            job["source"],
            str(job.get("source_job_id", "")),
            job["company"],
            job["title"],
            job.get("location", ""),
            int(bool(job.get("remote"))),
            job["url"],
            job.get("description", ""),
            job.get("posted_at", ""),
            ts,
            ts,
        ),
    )
    return cur.lastrowid, True


def already_applied(conn, company: str, title: str, location: str = "") -> bool:
    """The guard you actually care about: have I sent this before?"""
    key = make_dedup_key(company, title, location)
    cur = conn.execute(
        """SELECT 1 FROM jobs j
           JOIN applications a ON a.job_id = j.id
           WHERE j.dedup_key = ?""",
        (key,),
    )
    return cur.fetchone() is not None


def is_blocked(conn, company: str) -> bool:
    cur = conn.execute(
        "SELECT 1 FROM companies_blocked WHERE company = ?", (_norm(company),)
    )
    return cur.fetchone() is not None


def block_company(conn, company: str, reason: str = ""):
    conn.execute(
        "INSERT OR REPLACE INTO companies_blocked VALUES (?,?,?)",
        (_norm(company), reason, now()),
    )


def set_score(conn, job_id: int, score: float, reasons: list[str]):
    conn.execute(
        "UPDATE jobs SET match_score = ?, match_reasons = ?, status = 'scored' WHERE id = ?",
        (score, json.dumps(reasons), job_id),
    )


def set_status(conn, job_id: int, status: str):
    conn.execute("UPDATE jobs SET status = ? WHERE id = ?", (status, job_id))


def record_application(conn, job_id: int, resume_path: str, resume_version: str,
                       cover_letter_path: str = "", submitted_by: str = "human",
                       notes: str = ""):
    conn.execute(
        """INSERT OR REPLACE INTO applications
           (job_id, applied_at, resume_path, cover_letter_path, resume_version,
            submitted_by, outcome, notes)
           VALUES (?,?,?,?,?,?, 'pending', ?)""",
        (job_id, now(), resume_path, cover_letter_path, resume_version,
         submitted_by, notes),
    )
    set_status(conn, job_id, "applied")


def queue(conn, status: str = "scored", limit: int = 50, min_score: float = 0.0):
    """Jobs ready for the next stage, best matches first, never-applied only."""
    rows = conn.execute(
        """SELECT j.* FROM jobs j
           LEFT JOIN applications a ON a.job_id = j.id
           WHERE j.status = ? AND a.id IS NULL
             AND COALESCE(j.match_score, 0) >= ?
           ORDER BY j.match_score DESC, j.first_seen DESC""",
        (status, min_score),
    ).fetchall()
    # companies_blocked.company is stored normalized (see block_company); jobs.company
    # is stored raw, so the exclusion has to be done in Python via is_blocked(), not SQL.
    out = [r for r in rows if not is_blocked(conn, r["company"])]
    return out[:limit]


def stats(conn) -> dict:
    def one(q, *a):
        return conn.execute(q, a).fetchone()[0]

    return {
        "jobs_tracked": one("SELECT COUNT(*) FROM jobs"),
        "applied": one("SELECT COUNT(*) FROM applications"),
        "pending_review": one("SELECT COUNT(*) FROM jobs WHERE status='filled'"),
        "skipped": one("SELECT COUNT(*) FROM jobs WHERE status='skipped'"),
        "interviews": one("SELECT COUNT(*) FROM applications WHERE outcome='interview'"),
        "rejected": one("SELECT COUNT(*) FROM applications WHERE outcome='rejected'"),
    }
