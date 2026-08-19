"""
Adapters for public ATS job-board APIs.

Why these four: Greenhouse, Lever, Ashby and Workable all expose their job
boards as documented public JSON endpoints intended for embedding. That means
no scraping, no headless browser, no ToS gray zone, and no HTML that breaks
every time a company restyles its careers page.

Not included on purpose: LinkedIn and Indeed. Their ToS prohibit automated
collection and they actively fingerprint bots. Scraping them is the fastest
way to get your account restricted.
"""

import html
import re
import time

import requests

UA = "jobflow/0.1 (personal job search tool)"
TIMEOUT = 20

_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\n{3,}")


def _clean(raw: str) -> str:
    """HTML job description -> readable plain text for the LLM."""
    if not raw:
        return ""
    txt = re.sub(r"<(br|/p|/li|/div|/h\d)[^>]*>", "\n", raw, flags=re.I)
    txt = re.sub(r"<li[^>]*>", "• ", txt, flags=re.I)
    txt = _TAG.sub("", txt)
    txt = html.unescape(txt)
    txt = "\n".join(line.strip() for line in txt.splitlines())
    return _WS.sub("\n\n", txt).strip()


def _get(url: str, **kw):
    r = requests.get(url, headers={"User-Agent": UA}, timeout=TIMEOUT, **kw)
    r.raise_for_status()
    return r.json()


def _is_remote(text: str) -> bool:
    return bool(re.search(r"\bremote\b|\bwork from home\b|\bdistributed\b", text or "", re.I))


# --------------------------------------------------------------------------- #
# Greenhouse
# --------------------------------------------------------------------------- #
def greenhouse(board_token: str, company_name: str = "") -> list[dict]:
    url = f"https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs?content=true"
    data = _get(url)
    company = company_name or board_token
    out = []
    for j in data.get("jobs", []):
        loc = (j.get("location") or {}).get("name", "")
        out.append({
            "source": "greenhouse",
            "source_job_id": j.get("id"),
            "company": company,
            "title": j.get("title", ""),
            "location": loc,
            "remote": _is_remote(f"{loc} {j.get('title','')}"),
            "url": j.get("absolute_url", ""),
            "description": _clean(j.get("content", "")),
            "posted_at": (j.get("updated_at") or "")[:10],
        })
    return out


# --------------------------------------------------------------------------- #
# Lever
# --------------------------------------------------------------------------- #
def lever(company_slug: str, company_name: str = "") -> list[dict]:
    url = f"https://api.lever.co/v0/postings/{company_slug}?mode=json"
    data = _get(url)
    company = company_name or company_slug
    out = []
    for j in data:
        cats = j.get("categories") or {}
        loc = cats.get("location", "") or ""
        desc = j.get("descriptionPlain") or _clean(j.get("description", ""))
        for lst in j.get("lists", []):
            desc += f"\n\n{lst.get('text','')}\n{_clean(lst.get('content',''))}"
        out.append({
            "source": "lever",
            "source_job_id": j.get("id"),
            "company": company,
            "title": j.get("text", ""),
            "location": loc,
            "remote": _is_remote(f"{loc} {cats.get('commitment','')}"),
            "url": j.get("hostedUrl", ""),
            "description": desc.strip(),
            "posted_at": time.strftime("%Y-%m-%d", time.gmtime((j.get("createdAt") or 0) / 1000)),
        })
    return out


# --------------------------------------------------------------------------- #
# Ashby
# --------------------------------------------------------------------------- #
def ashby(board_name: str, company_name: str = "") -> list[dict]:
    url = f"https://api.ashbyhq.com/posting-api/job-board/{board_name}?includeCompensation=false"
    data = _get(url)
    company = company_name or board_name
    out = []
    for j in data.get("jobs", []):
        loc = j.get("location", "") or ""
        out.append({
            "source": "ashby",
            "source_job_id": j.get("id"),
            "company": company,
            "title": j.get("title", ""),
            "location": loc,
            "remote": bool(j.get("isRemote")) or _is_remote(loc),
            "url": j.get("jobUrl", "") or j.get("applyUrl", ""),
            "description": _clean(j.get("descriptionHtml", "")) or j.get("descriptionPlain", ""),
            "posted_at": (j.get("publishedAt") or "")[:10],
        })
    return out


# --------------------------------------------------------------------------- #
# Workable
# --------------------------------------------------------------------------- #
def workable(subdomain: str, company_name: str = "") -> list[dict]:
    url = f"https://apply.workable.com/api/v1/widget/accounts/{subdomain}?details=true"
    data = _get(url)
    company = company_name or data.get("name") or subdomain
    out = []
    for j in data.get("jobs", []):
        loc = ", ".join(filter(None, [j.get("city"), j.get("state"), j.get("country")]))
        out.append({
            "source": "workable",
            "source_job_id": j.get("shortcode"),
            "company": company,
            "title": j.get("title", ""),
            "location": loc,
            "remote": _is_remote(f"{loc} {j.get('title','')}"),
            "url": j.get("url", "") or j.get("application_url", ""),
            "description": _clean(j.get("description", "")) + "\n" + _clean(j.get("requirements", "")),
            "posted_at": (j.get("published_on") or "")[:10],
        })
    return out


FETCHERS = {
    "greenhouse": greenhouse,
    "lever": lever,
    "ashby": ashby,
    "workable": workable,
}


def fetch(source: str, slug: str, company_name: str = "") -> list[dict]:
    fn = FETCHERS.get(source)
    if not fn:
        raise ValueError(f"unknown source: {source}")
    return fn(slug, company_name)
