# jobflow

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Try the demo](https://img.shields.io/badge/demo-live-2452e8)](https://krishnatejaganesh.github.io/jobflow/)

Local-first job application pipeline. Aggregates postings from ATS job boards,
never resurfaces a job you already applied to, generates an ATS-parseable resume
tailored per role, and autofills the application form for your review.

**Works with zero setup beyond installing it — no API key, no signup, no
subscription.** Tailoring runs on a free deterministic engine by default.
If you want LLM-rewritten bullets and gap analysis, that's an optional
upgrade you opt into with your own key — never required.

Runs on your machine. No account, your data stays local.

```
fetch  ──▶  score  ──▶  tailor  ──▶  apply  ──▶  log
 ATS APIs   keyword    resume        Playwright   SQLite
            + filters  + PDF         autofill     (dedup)
```

## Setup

```bash
pip install -r requirements.txt
playwright install chromium
```

That's it — `tailor` works immediately using the built-in rule-based engine
(see [Two tailoring engines](#two-tailoring-engines) below). No `.env`, no
API key, nothing to sign up for.

Before running it against real jobs, fill in three files:

| File | What goes in it |
|---|---|
| `data/master_resume.json` | **Everything** you've ever done. Kitchen sink. The tailorer selects from this and is forbidden from adding anything not in it — so anything missing here can never appear on a tailored resume. |
| `data/profile.json` | Contact details (used for form autofill) + the skills/titles/dealbreakers that drive scoring. |
| `config.yaml` | Which company job boards to pull from. |

## Usage

```bash
python -m jobflow fetch                  # pull new listings
python -m jobflow score                  # rank against your profile
python -m jobflow tailor --limit 5 --cover   # generate resume + cover letter PDFs
python -m jobflow apply --limit 3        # open + autofill for review
python -m jobflow status                 # pipeline + application history

python -m jobflow run                    # fetch + score + tailor in one shot
python -m jobflow log Initech interview  # record an outcome
```

Output lands in `output/<company>_<title>/` — `resume.pdf`, `cover_letter.pdf`,
`tailored.json`.

Schedule `run` via cron. Postings under 24 hours old get materially better
response rates, so twice daily beats weekly.

```cron
0 8,16 * * *  cd /path/to/jobflow && python -m jobflow run >> jobflow.log 2>&1
```

## The dedup guarantee

The thing you actually asked for. Every job gets a key of
`sha1(normalized_company + normalized_title + normalized_location)`, with
seniority noise, req numbers, and "(Remote)" suffixes stripped first. So this:

```
Greenhouse:  Acme AI  / "Senior Software Engineer, ML Platform"
Lever:       acme ai  / "Senior Software Engineer, ML Platform (Remote) - R12345"
```

is one job, not two. Once `applications` has a row for it, `fetch` filters it out
at ingest and it never appears in a queue again — even if the company reposts it
next quarter under a new req.

## Why it stops before submitting

`apply` fills the form and hands you the browser. It does not click Submit.

- Screening questions ("why this company", visa status, salary expectations) are
  where applications are won or lost. A model guessing at them unsupervised
  produces exactly the generic output recruiters filter for.
- Blind submission means silent failures: a missed selector answers "years of
  Python" as blank, and you never know.
- Sustained autonomous submission at volume is what gets accounts flagged.

Filling a form you then review is not the same act as a bot applying for you.
The 90 seconds of retyping your name, email, links, and re-uploading a PDF is
the part worth automating. The 20 seconds of reading before you submit is the
part worth keeping.

`JOBFLOW_AUTOSUBMIT=1` is deliberately left unimplemented. If you wire it up,
that's your call and your account.

## Why these job boards

Greenhouse, Lever, Ashby and Workable publish their boards as documented public
JSON endpoints meant for embedding. No scraping, no headless browser, no HTML
that breaks when a company restyles its careers page.

LinkedIn and Indeed are deliberately absent. Their terms prohibit automated
collection, they fingerprint bots aggressively, and a restricted LinkedIn account
costs you more than the listings are worth. Most companies post to their own ATS
anyway — that's the same req, upstream, usually earlier.

To add a company, find its slug and append to `config.yaml`:

```
boards.greenhouse.io/SLUG      →  {source: greenhouse, slug: SLUG}
jobs.lever.co/SLUG             →  {source: lever, slug: SLUG}
jobs.ashbyhq.com/SLUG          →  {source: ashby, slug: SLUG}
apply.workable.com/SLUG        →  {source: workable, slug: SLUG}
```

The board list is the single biggest lever on result quality. Twelve companies
gets you a trickle; eighty gets you a real pipeline.

## Two tailoring engines

`tailor` picks an engine automatically based on whether `LLM_PROVIDER` is set
in `.env` — a stray API key sitting in your environment from some other
project is *not* enough to trigger it; you have to opt in on purpose.

| | Rule-based (default) | LLM (opt-in) |
|---|---|---|
| Cost | Free | Paid API calls |
| Setup | None | `.env` + `OPENAI_API_KEY` or `ANTHROPIC_API_KEY` |
| What it does | Reorders skills/bullets by keyword overlap with the job | Also rewrites bullets in the job's own terminology and analyzes requirement gaps |
| Fabrication risk | None — it only ever copies and reorders your own text | Guarded by a system prompt + post-hoc `tailor._verify()` check (see below) |

**Rule-based** (`jobflow/tailor_rules.py`) is a keyword-overlap engine, not an
LLM. It can reorder bullets and skills toward what the job description
mentions, but it never rewrites a sentence or invents anything — there's
literally no code path for it to add content that isn't already in your
master resume. That also means it can't do semantic gap analysis (`gaps` is
always empty) or reword bullets to mirror the job's phrasing. It's what
`tailor` uses whenever `LLM_PROVIDER` is unset.

**LLM** (`jobflow/tailor.py`, opt-in via `LLM_PROVIDER=openai` or
`anthropic` in `.env`) can additionally rewrite wording to mirror the job's
own terminology, drop irrelevant bullets, promote a buried project, and fill
in the `gaps` field with what the job wants that you don't have. It may not
invent employers, titles, dates, degrees, metrics, or skills — that
constraint is in the system prompt *and* enforced after the fact:
`tailor._verify()` diffs the output against your master resume and flags any
employer, school, or skill that appeared from nowhere. Warnings print during
`tailor`. Read them.

This isn't only an ethics point, though it is that. Fabricated experience fails
in the first technical screen or the background check, and a rescinded offer costs
more than the interview you'd have missed.

Two consequences worth internalizing, regardless of which engine you use:

- Garbage in, garbage out. If your master resume says "improved performance",
  every tailored version says something equally vague. Put the numbers in.
- With the LLM engine, the `gaps` field tells you what the job wants that you
  don't have. It's one of the most useful outputs in the file. Don't let it
  embarrass you into padding the master resume — use it to decide what to
  actually go learn.

## Honest limits

- **Volume is not the win condition.** 40 tailored applications beat 400 generic
  ones, and the tools selling you 400 are optimizing for a number that doesn't
  correlate with offers. The bottleneck in most searches isn't applications sent.
- **Autofill breaks.** ATS vendors change their DOM. Selectors in `apply.py` will
  need occasional maintenance. That's the cost of not paying a subscription.
- **Referrals still outperform everything here.** This pipeline is for the cold
  channel. It doesn't replace talking to people, and for research-adjacent roles
  as a PhD student, it probably shouldn't be your primary channel at all.

## Layout

```
jobflow/
├── config.yaml              boards + filters
├── data/
│   ├── master_resume.json   your complete history
│   ├── profile.json         scoring weights + autofill contact
│   └── jobflow.db           SQLite (created on first run)
├── jobflow/
│   ├── db.py                schema, dedup keys, application log
│   ├── sources/ats.py       Greenhouse / Lever / Ashby / Workable
│   ├── aggregate.py         fetch + filter + dedup
│   ├── match.py             keyword scoring
│   ├── tailor_rules.py      free rule-based tailoring (default engine)
│   ├── tailor.py            optional LLM tailoring + fabrication check
│   ├── render.py            ATS-safe PDF
│   ├── apply.py             Playwright autofill
│   └── cli.py
├── tests/                   unit tests — python3 -m unittest discover -s tests
├── docs/                    GitHub Pages landing page + in-browser demo
└── output/                  generated packages, per job
```

## Open source

MIT licensed — free to use, fork, and modify. Built for job-seekers, not as
a SaaS funnel; there's no paid tier, no telemetry, no account to create.

- Try the tailoring engine in your browser, no install, at the project's
  [GitHub Pages site](https://krishnatejaganesh.github.io/jobflow/).
- Found a bug or a stale board slug? Issues and PRs welcome.
- Run the test suite before sending a PR: `python3 -m unittest discover -s tests -v`.
