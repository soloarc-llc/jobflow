"""
Deterministic, dependency-free resume tailoring: no LLM, no API key, no cost.

Reorders and selects from the master resume based on keyword overlap with the
job description. Never rewrites or invents text, so fabrication is impossible
by construction — there's nothing for a fabrication check to catch here (see
tailor._verify, which guards the LLM path instead).

Kept stdlib-only on purpose: this module is also loaded verbatim into the
in-browser demo on the GitHub Pages site via Pyodide, so it has to run with
zero external dependencies.
"""

import hashlib
import json
import re

# Word chars, allowing an internal dot (node.js, 3.10) without swallowing a
# trailing sentence period onto the last word of a bullet.
_WORD = re.compile(r"[a-z0-9+#]+(?:\.[a-z0-9+#]+)*")


def _tokens(text: str) -> set[str]:
    return set(_WORD.findall((text or "").lower()))


def _score(text: str, keywords: set[str]) -> int:
    return len(_tokens(text) & keywords)


def _sort_skills(skills: list[str], keywords: set[str]) -> list[str]:
    return sorted(skills, key=lambda s: _score(s, keywords), reverse=True)


def _sort_bullets(bullets: list[str], keywords: set[str]) -> list[str]:
    scored = [(b, _score(b, keywords)) for b in bullets if b]
    scored.sort(key=lambda pair: pair[1], reverse=True)
    return [b for b, _ in scored]


def tailor(master: dict, job: dict) -> dict:
    """
    Reorder skills and bullets by relevance to the job. Everything in the
    output is copied from master — never rewritten, never invented.
    """
    text = f"{job.get('title','')}\n{job.get('description','')}"
    keywords = _tokens(text)

    skills = list(master.get("skills", []))
    matched = [s for s in skills if _tokens(s) & keywords]

    experience = []
    for e in master.get("experience", []):
        entry = dict(e)
        entry["bullets"] = _sort_bullets(e.get("bullets", []), keywords)
        experience.append(entry)

    projects = []
    for p in master.get("projects", []):
        entry = dict(p)
        entry["bullets"] = _sort_bullets(p.get("bullets", []), keywords)
        projects.append(entry)

    data = {
        "summary": master.get("summary", ""),
        "skills": _sort_skills(skills, keywords),
        "experience": experience,
        "projects": projects,
        "education": master.get("education", []),
        "keywords_matched": matched,
        "gaps": [],  # semantic gap analysis needs an LLM; left empty rather than faked
        "fit_notes": (
            "Rule-based tailoring: bullets and skills were reordered by keyword "
            "overlap with this job description. Nothing was reworded or invented. "
            "Set LLM_PROVIDER in .env to opt into LLM tailoring for reworded bullets "
            "and requirement-gap analysis."
        ),
        "_warnings": [],  # nothing can be fabricated by construction
        "_mode": "rule-based",
    }
    data["_version"] = hashlib.sha1(
        json.dumps(data, sort_keys=True).encode()
    ).hexdigest()[:12]
    data["contact"] = master.get("contact", {})
    return data


def cover_letter(tailored: dict, job: dict) -> str:
    """Plain mail-merge cover letter — deliberately no attempt at eloquence
    the tool can't back up without an LLM."""
    company = job.get("company", "this role")
    title = job.get("title", "the position")

    bullets = []
    for e in tailored.get("experience", []):
        bullets.extend(e.get("bullets", []))

    opener = bullets[0] if bullets else tailored.get("summary", "")
    para1 = f"I'm applying for {title} at {company}. {opener}".strip()

    rest = [b for b in bullets[1:3] if b]
    para2 = " ".join(rest) if rest else tailored.get("summary", "")

    para3 = "I'd welcome the chance to talk more about how this experience applies here."

    return "\n\n".join(p for p in [para1, para2, para3] if p.strip())
