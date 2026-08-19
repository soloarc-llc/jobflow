"""
Score each job against your profile BEFORE spending LLM tokens on tailoring.

Two-stage on purpose:
  1. Deterministic keyword scoring (free, instant) — kills 80% of noise.
  2. LLM scoring (optional, --deep) only on what survives stage 1.

Scoring a thousand job descriptions with an LLM costs real money and adds
nothing over keyword matching for obvious mismatches.
"""

import json
import re

from . import db

# Word chars, allowing an internal dot (node.js, 3.10) without swallowing a
# trailing sentence period onto the last word.
_WORD = re.compile(r"[a-z0-9+#]+(?:\.[a-z0-9+#]+)*")


def _tokens(text: str) -> set[str]:
    return set(_WORD.findall((text or "").lower()))


def _phrase_hits(text: str, phrases: list[str]) -> list[str]:
    low = (text or "").lower()
    return [p for p in phrases if p.lower() in low]


# Rough seniority ladder — used to penalize roles far above/below your level.
SENIORITY = {
    "intern": 0, "internship": 0,
    "junior": 1, "entry": 1, "associate": 1, "new grad": 1, "graduate": 1,
    "": 2, "mid": 2,
    "senior": 3, "sr": 3, "lead": 4, "staff": 4, "principal": 5,
    "manager": 4, "director": 6, "vp": 7, "head of": 6, "chief": 8,
}


def detect_seniority(title: str) -> int:
    t = title.lower()
    best = 2
    for word, level in SENIORITY.items():
        if word and re.search(rf"\b{re.escape(word)}\b", t):
            best = level
    return best


def score_job(job: dict, profile: dict) -> tuple[float, list[str]]:
    """
    Returns (0..100, reasons). Weighted so that must-have skills dominate;
    a job can look great on nice-to-haves and still score low.
    """
    text = f"{job.get('title','')}\n{job.get('description','')}"
    reasons, score = [], 0.0

    must = profile.get("must_have_skills", [])
    nice = profile.get("nice_to_have_skills", [])
    kill = profile.get("dealbreakers", [])

    # Dealbreakers: hard zero. (e.g. "security clearance", "10+ years")
    hits = _phrase_hits(text, kill)
    if hits:
        return 0.0, [f"dealbreaker: {', '.join(hits[:3])}"]

    # Must-have skill coverage — 50 pts
    if must:
        found = _phrase_hits(text, must)
        cov = len(found) / len(must)
        score += cov * 50
        reasons.append(f"core skills {len(found)}/{len(must)}: {', '.join(found[:6]) or 'none'}")

    # Nice-to-have — 20 pts
    if nice:
        found = _phrase_hits(text, nice)
        score += min(len(found) / max(len(nice), 1), 1.0) * 20
        if found:
            reasons.append(f"bonus skills: {', '.join(found[:5])}")

    # Title relevance — 20 pts
    target_titles = profile.get("target_titles", [])
    tl = job.get("title", "").lower()
    if any(t.lower() in tl for t in target_titles):
        score += 20
        reasons.append("title matches a target role")
    else:
        overlap = _tokens(job.get("title", "")) & _tokens(" ".join(target_titles))
        overlap -= {"and", "of", "the", "a", "in", "for"}
        if overlap:
            score += 10
            reasons.append(f"partial title overlap: {', '.join(sorted(overlap)[:4])}")

    # Seniority fit — 10 pts, penalize distance
    my_level = profile.get("seniority_level", 2)
    gap = abs(detect_seniority(job.get("title", "")) - my_level)
    score += max(0, 10 - gap * 4)
    if gap >= 2:
        reasons.append(f"seniority gap of {gap} levels")

    # Remote preference
    if profile.get("prefer_remote") and job.get("remote"):
        score = min(100, score + 5)
        reasons.append("remote")

    return round(min(score, 100), 1), reasons


def run(profile_path: str = "data/profile.json", limit: int = 500,
        verbose: bool = True) -> dict:
    with open(profile_path) as f:
        profile = json.load(f)

    db.init()
    scored = skipped = 0
    threshold = profile.get("min_score", 45)

    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM jobs WHERE status = 'new' LIMIT ?", (limit,)
        ).fetchall()

        for row in rows:
            job = dict(row)
            score, reasons = score_job(job, profile)
            db.set_score(conn, job["id"], score, reasons)
            if score < threshold:
                db.set_status(conn, job["id"], "skipped")
                skipped += 1
            else:
                scored += 1
                if verbose:
                    print(f"  {score:>5.1f}  {job['company'][:20]:<20} {job['title'][:45]}")

    if verbose:
        print(f"\n{scored} above threshold ({threshold}), {skipped} skipped")
    return {"scored": scored, "skipped": skipped}
