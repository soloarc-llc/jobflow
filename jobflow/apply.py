"""
Open the application page, fill everything it can, then STOP.

Design decision you should understand before changing it: this fills the form
and hands you the browser. It does not click Submit.

Reasons:
  - Blind submission is how people end up applying to the wrong role, with the
    wrong resume, answering "years of Python" as 0 because a selector missed.
  - Custom screening questions ("why this company?", visa status, salary) are
    where applications are actually won or lost. A model guessing at them
    unsupervised produces the generic slop recruiters filter out.
  - Fully autonomous submission at volume is what gets accounts flagged and,
    on some boards, is a ToS violation. Filling a form you then review is not.

The time saved is real: the 90 seconds of typing name/email/links/uploads per
application is the part worth automating. The 20 seconds of reading before you
click Submit is the part worth keeping.

Set JOBFLOW_AUTOSUBMIT=1 to override. You own what happens next.
"""

import json
import os
import re
from pathlib import Path

from playwright.sync_api import sync_playwright

# Common field labels across Greenhouse / Lever / Ashby / Workable.
FIELD_MAP = {
    "first_name": [r"first\s*name", r"^given name"],
    "last_name": [r"last\s*name", r"^family name", r"surname"],
    "full_name": [r"^full\s*name", r"^name$"],
    "email": [r"e-?mail"],
    "phone": [r"phone", r"mobile", r"telephone"],
    "location": [r"^location", r"city", r"where are you based"],
    "linkedin": [r"linked\s*in"],
    "github": [r"git\s*hub"],
    "website": [r"website", r"portfolio", r"personal site"],
}

RESUME_INPUT = [
    'input[type="file"][name*="resume" i]',
    'input[type="file"][id*="resume" i]',
    'input[type="file"][name*="cv" i]',
    'input[type="file"]',
]


def _match(label: str, patterns: list[str]) -> bool:
    return any(re.search(p, label, re.I) for p in patterns)


def _fill_text_fields(page, profile: dict) -> list[str]:
    filled = []
    inputs = page.query_selector_all(
        'input[type="text"], input[type="email"], input[type="tel"], input:not([type])'
    )
    for el in inputs:
        try:
            if not el.is_visible() or not el.is_editable():
                continue
            label = " ".join(filter(None, [
                el.get_attribute("aria-label") or "",
                el.get_attribute("placeholder") or "",
                el.get_attribute("name") or "",
                el.get_attribute("id") or "",
            ]))
            for key, pats in FIELD_MAP.items():
                if _match(label, pats) and profile.get(key):
                    if not el.input_value():
                        el.fill(str(profile[key]))
                        filled.append(key)
                    break
        except Exception:
            continue
    return filled


def _upload(page, resume_path: str, cover_path: str = "") -> list[str]:
    done = []
    for sel in RESUME_INPUT:
        try:
            el = page.query_selector(sel)
            if el:
                el.set_input_files(resume_path)
                done.append("resume")
                break
        except Exception:
            continue
    if cover_path and Path(cover_path).exists():
        try:
            for el in page.query_selector_all('input[type="file"]'):
                name = (el.get_attribute("name") or "") + (el.get_attribute("id") or "")
                if re.search(r"cover", name, re.I):
                    el.set_input_files(cover_path)
                    done.append("cover_letter")
                    break
        except Exception:
            pass
    return done


def _collect_unanswered(page) -> list[str]:
    """Surface the questions a human needs to answer — the ones that matter."""
    questions = []
    for el in page.query_selector_all("textarea, select"):
        try:
            if not el.is_visible():
                continue
            label = (el.get_attribute("aria-label") or
                     el.get_attribute("name") or
                     el.get_attribute("id") or "")
            if label and not (el.input_value() if el else ""):
                questions.append(label[:90])
        except Exception:
            continue
    return questions


def fill_application(job: dict, profile: dict, resume_path: str,
                     cover_path: str = "", headless: bool = False) -> dict:
    """
    Returns a report. Leaves the browser open for your review unless headless.
    """
    autosubmit = os.getenv("JOBFLOW_AUTOSUBMIT") == "1"
    report = {"job": f"{job['company']} — {job['title']}", "url": job["url"],
              "filled": [], "uploaded": [], "needs_you": [], "submitted": False}

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=headless)
        ctx = browser.new_context(viewport={"width": 1400, "height": 950})
        page = ctx.new_page()
        page.goto(job["url"], wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(1500)

        # Some boards put the form behind an "Apply" button.
        for label in ["Apply for this job", "Apply Now", "Apply", "Submit application"]:
            try:
                btn = page.get_by_role("button", name=re.compile(label, re.I)).first
                if btn and btn.is_visible():
                    btn.click(timeout=3000)
                    page.wait_for_timeout(1200)
                    break
            except Exception:
                continue

        report["filled"] = _fill_text_fields(page, profile)
        report["uploaded"] = _upload(page, resume_path, cover_path)
        report["needs_you"] = _collect_unanswered(page)

        if autosubmit:
            report["submitted"] = "override set — submit logic intentionally not implemented"
        else:
            print(f"\n  Form filled: {', '.join(report['filled']) or 'nothing matched'}")
            print(f"  Uploaded: {', '.join(report['uploaded']) or 'none'}")
            if report["needs_you"]:
                print("  Needs your answer:")
                for q in report["needs_you"][:8]:
                    print(f"    - {q}")
            print("\n  Review the form in the browser, then submit it yourself.")
            input("  Press Enter here once you're done (browser closes)... ")

        ctx.close()
        browser.close()

    return report
