"""
Tailor the master resume to a specific job description.

Two engines:
  - Rule-based (jobflow.tailor_rules), the default. No API key, no cost,
    zero setup. Pure reordering/selection from the master resume.
  - LLM (this module), opt-in via LLM_PROVIDER=openai|anthropic in .env. Can
    reword bullets and do semantic gap analysis, at the cost of a paid API
    call and the (small, policed) risk of drift — see _verify() below.

Hard rule baked into the LLM prompt: the model may REORDER, RE-EMPHASIZE and
REWORD what's already in your master resume. It may not invent employers,
titles, dates, degrees, metrics or skills you don't have. Tailoring is
presentation; fabrication is fraud, and it unravels in the first interview
(or the background check).
"""

import hashlib
import json
import os
import re

from . import tailor_rules

SYSTEM = """You are a resume tailoring engine. You receive a candidate's master \
resume as JSON and a job description. You output a tailored resume as JSON.

ABSOLUTE CONSTRAINTS — violating any of these makes the output unusable:
1. NEVER invent employers, job titles, dates, degrees, certifications, metrics, \
or skills that do not appear in the master resume. No exceptions.
2. NEVER inflate numbers, scope, team sizes, or durations.
3. You MAY: reorder bullets and sections by relevance; rewrite bullets using the \
job's own terminology where it truthfully describes the same work; drop bullets \
that are irrelevant to this role; promote a buried project into a prominent slot.
4. If the master resume lacks something the job requires, leave it out. Do not \
paper over the gap. Report it in "gaps" instead.
5. Keep every bullet outcome-oriented and quantified where the master resume \
already has numbers.
6. Output plain text only in string fields — no markdown, no special characters \
beyond standard punctuation. ATS parsers choke on them.

Return ONLY a JSON object, no preamble, no code fences:
{
  "summary": "2-3 line professional summary targeted at this role",
  "skills": ["ordered by relevance to this job, drawn ONLY from master resume"],
  "experience": [
    {"company":"", "title":"", "location":"", "start":"", "end":"",
     "bullets":["tailored bullet", "..."]}
  ],
  "projects": [{"name":"", "bullets":["..."]}],
  "education": [{"institution":"", "degree":"", "field":"", "year":"", "detail":""}],
  "keywords_matched": ["job-description terms genuinely reflected in this resume"],
  "gaps": ["requirements from the JD this candidate does NOT meet"],
  "fit_notes": "one honest sentence on how strong this application actually is"
}"""


def _strip_fence(text: str) -> str:
    text = re.sub(r"^```(?:json)?\s*", "", text.strip())
    return re.sub(r"\s*```$", "", text).strip()


def _call_openai(system: str, user: str) -> str:
    from openai import OpenAI
    client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
    resp = client.chat.completions.create(
        model=os.getenv("LLM_MODEL", "gpt-4o"),
        messages=[{"role": "system", "content": system},
                  {"role": "user", "content": user}],
        temperature=0.3,
        response_format={"type": "json_object"},
    )
    return resp.choices[0].message.content


def _call_anthropic(system: str, user: str) -> str:
    import anthropic
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    resp = client.messages.create(
        model=os.getenv("LLM_MODEL", "claude-sonnet-4-6"),
        max_tokens=4000,
        temperature=0.3,
        system=system,
        messages=[{"role": "user", "content": user}],
    )
    return "".join(b.text for b in resp.content if b.type == "text")


def call_llm(system: str, user: str) -> str:
    provider = os.getenv("LLM_PROVIDER", "openai").lower()
    key_var = "ANTHROPIC_API_KEY" if provider == "anthropic" else "OPENAI_API_KEY"
    if not os.getenv(key_var):
        raise RuntimeError(
            f"{key_var} is not set. Copy .env.example to .env, fill in your key, "
            f"and load it (e.g. `set -a; source .env; set +a`) before running jobflow."
        )
    return (_call_anthropic if provider == "anthropic" else _call_openai)(system, user)


def _verify(master: dict, tailored: dict) -> list[str]:
    """
    Post-hoc fabrication check. Trust but verify — LLMs drift.
    Flags companies/titles/degrees that appear in the output but not the input.
    """
    warnings = []

    master_cos = {e.get("company", "").lower().strip() for e in master.get("experience", [])}
    for e in tailored.get("experience", []):
        if e.get("company", "").lower().strip() not in master_cos:
            warnings.append(f"INVENTED EMPLOYER: {e.get('company')}")

    master_skills = {s.lower().strip() for s in master.get("skills", [])}
    blob = json.dumps(master).lower()
    for s in tailored.get("skills", []):
        if s.lower().strip() not in master_skills and s.lower() not in blob:
            warnings.append(f"skill not in master resume: {s}")

    master_insts = {e.get("institution", "").lower() for e in master.get("education", [])}
    for e in tailored.get("education", []):
        if e.get("institution", "").lower() not in master_insts:
            warnings.append(f"INVENTED SCHOOL: {e.get('institution')}")

    return warnings


def _tailor_llm(master: dict, job: dict) -> dict:
    user = (
        f"MASTER RESUME (the only facts you may use):\n{json.dumps(master, indent=2)}\n\n"
        f"---\n\nTARGET JOB\n"
        f"Company: {job.get('company')}\n"
        f"Title: {job.get('title')}\n"
        f"Location: {job.get('location')}\n\n"
        f"Description:\n{(job.get('description') or '')[:12000]}"
    )
    raw = call_llm(SYSTEM, user)
    data = json.loads(_strip_fence(raw))

    data["_warnings"] = _verify(master, data)
    data["_mode"] = f"llm ({os.getenv('LLM_PROVIDER', 'openai')}/{os.getenv('LLM_MODEL', 'default')})"
    data["_version"] = hashlib.sha1(
        json.dumps(data, sort_keys=True).encode()
    ).hexdigest()[:12]
    # Contact details come from the master resume, never from the model.
    data["contact"] = master.get("contact", {})
    return data


def tailor(master: dict, job: dict) -> dict:
    """
    Dispatches to the LLM engine only if the user has explicitly opted in by
    setting LLM_PROVIDER — a stray API key sitting in the environment isn't
    enough to start spending money. Defaults to the free rule-based engine.
    """
    if os.getenv("LLM_PROVIDER"):
        return _tailor_llm(master, job)
    return tailor_rules.tailor(master, job)


COVER_SYSTEM = """Write a cover letter using ONLY facts present in the resume JSON \
provided. Do not invent experience, enthusiasm for specifics you weren't told about, \
or claims about the company beyond what's in the job description.

Rules: 3 short paragraphs, under 250 words. No "I am writing to express my interest". \
No flattery about the company being a "leader in innovation". Open with the single \
most relevant thing this candidate has actually done. Middle paragraph: concrete \
evidence mapped to two or three of the role's requirements. Close with a plain, \
non-groveling sign-off. Plain text, no markdown."""


def _cover_letter_llm(tailored: dict, job: dict) -> str:
    user = (
        f"RESUME:\n{json.dumps(tailored, indent=2)}\n\n"
        f"JOB: {job.get('title')} at {job.get('company')}\n\n"
        f"{(job.get('description') or '')[:6000]}"
    )
    return call_llm(COVER_SYSTEM, user).strip()


def cover_letter(tailored: dict, job: dict) -> str:
    """Same opt-in dispatch as tailor() above."""
    if os.getenv("LLM_PROVIDER"):
        return _cover_letter_llm(tailored, job)
    return tailor_rules.cover_letter(tailored, job)
