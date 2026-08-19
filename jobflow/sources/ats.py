"""
Adapters for public ATS job-board APIs.

Why these four: Greenhouse, Lever, Ashby and Workable all expose their job
boards as documented public JSON endpoints intended for embedding. That means
no scraping, no headless browser, no ToS gray zone, and no HTML that breaks
every time a company restyles its careers page.

Not included on purpose: LinkedIn and Indeed. Their ToS prohibit automated
collection and they actively fingerprint bots. Scraping them is the fastest
way to get your account restricted.

Each fetcher is split into network I/O (`<source>()`) and a pure
`parse_<source>(data, ...)` function with no I/O. The split exists so the
GitHub Pages web app — which does the HTTP call itself via browser `fetch()`
(these APIs are all CORS-open) — can hand the raw JSON to the exact same
parsing logic the CLI uses, instead of a parallel reimplementation that could
silently drift from it. `requests` is imported lazily inside `_get()`, the
only function that needs it, so the pure parsers stay dependency-free and
this module can be loaded into Pyodide (which doesn't ship `requests`
pre-installed) without pulling it in.
"""

import html
import re
import time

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
    import requests
    r = requests.get(url, headers={"User-Agent": UA}, timeout=TIMEOUT, **kw)
    r.raise_for_status()
    return r.json()


def _is_remote(text: str) -> bool:
    return bool(re.search(r"\bremote\b|\bwork from home\b|\bdistributed\b", text or "", re.I))


URL_BUILDERS = {
    "greenhouse": lambda slug: f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true",
    "lever": lambda slug: f"https://api.lever.co/v0/postings/{slug}?mode=json",
    "ashby": lambda slug: f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=false",
    "workable": lambda slug: f"https://apply.workable.com/api/v1/widget/accounts/{slug}?details=true",
}


def board_url(source: str, slug: str) -> str:
    """The URL a board's raw JSON lives at. Pure/no I/O — used by both the
    CLI's own fetchers below and the GitHub Pages app, which does the actual
    HTTP call itself via browser fetch()."""
    fn = URL_BUILDERS.get(source)
    if not fn:
        raise ValueError(f"unknown source: {source}")
    return fn(slug)


# --------------------------------------------------------------------------- #
# Greenhouse
# --------------------------------------------------------------------------- #
def parse_greenhouse(data: dict, company_name: str = "", slug: str = "") -> list[dict]:
    company = company_name or slug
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


def greenhouse(board_token: str, company_name: str = "") -> list[dict]:
    data = _get(board_url("greenhouse", board_token))
    return parse_greenhouse(data, company_name, board_token)


# --------------------------------------------------------------------------- #
# Lever
# --------------------------------------------------------------------------- #
def parse_lever(data: list, company_name: str = "", slug: str = "") -> list[dict]:
    company = company_name or slug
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


def lever(company_slug: str, company_name: str = "") -> list[dict]:
    data = _get(board_url("lever", company_slug))
    return parse_lever(data, company_name, company_slug)


# --------------------------------------------------------------------------- #
# Ashby
# --------------------------------------------------------------------------- #
def parse_ashby(data: dict, company_name: str = "", slug: str = "") -> list[dict]:
    company = company_name or slug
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


def ashby(board_name: str, company_name: str = "") -> list[dict]:
    data = _get(board_url("ashby", board_name))
    return parse_ashby(data, company_name, board_name)


# --------------------------------------------------------------------------- #
# Workable
# --------------------------------------------------------------------------- #
def parse_workable(data: dict, company_name: str = "", slug: str = "") -> list[dict]:
    company = company_name or data.get("name") or slug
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


def workable(subdomain: str, company_name: str = "") -> list[dict]:
    data = _get(board_url("workable", subdomain))
    return parse_workable(data, company_name, subdomain)


FETCHERS = {
    "greenhouse": greenhouse,
    "lever": lever,
    "ashby": ashby,
    "workable": workable,
}

PARSERS = {
    "greenhouse": parse_greenhouse,
    "lever": parse_lever,
    "ashby": parse_ashby,
    "workable": parse_workable,
}


def fetch(source: str, slug: str, company_name: str = "") -> list[dict]:
    fn = FETCHERS.get(source)
    if not fn:
        raise ValueError(f"unknown source: {source}")
    return fn(slug, company_name)


def parse(source: str, data, company_name: str = "", slug: str = "") -> list[dict]:
    """Pure counterpart to fetch(): takes already-fetched JSON instead of a
    URL. Used by the GitHub Pages app, which does the HTTP call itself."""
    fn = PARSERS.get(source)
    if not fn:
        raise ValueError(f"unknown source: {source}")
    return fn(data, company_name, slug)
