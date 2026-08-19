"use strict";

/* ============================================================
   jobflow web app — fetch/score/tailor entirely in the browser.
   All correctness-sensitive logic (dedup keys, scoring, tailoring,
   ATS parsing, board URLs) runs through the real Python package
   loaded into Pyodide — this file only handles network I/O (the
   one thing that has to happen in JS), localStorage, and the DOM.
   ============================================================ */

const LS = {
  master: "jobflow.masterResume",
  profile: "jobflow.profile",
  boards: "jobflow.boards",
  filters: "jobflow.filters",
  jobs: "jobflow.jobs",
  appliedKeys: "jobflow.appliedKeys",
  blockedCompanies: "jobflow.blockedCompanies",
};

// A browser's localStorage quota (often 5-10MB/origin) is much tighter than
// the CLI's SQLite file, so unlike aggregate.py this trims what it stores:
// descriptions are capped and the total job count is bounded, keeping the
// highest-scoring jobs when the cap is hit.
const MAX_DESCRIPTION_CHARS = 4000;
const MAX_STORED_JOBS = 400;

const PACKAGE_FILES = [
  "jobflow/__init__.py",
  "jobflow/db.py",
  "jobflow/match.py",
  "jobflow/tailor_rules.py",
  "jobflow/sources/__init__.py",
  "jobflow/sources/ats.py",
];

const GLUE_SOURCE = `
import sys, json
sys.path.insert(0, "/jf")
import jobflow.db as db
import jobflow.match as match
import jobflow.tailor_rules as tailor_rules
import jobflow.sources.ats as ats

def js_board_url(source, slug):
    return ats.board_url(source, slug)

def js_parse(source, data_json, company_name, slug):
    data = json.loads(data_json)
    return json.dumps(ats.parse(source, data, company_name, slug))

def js_dedup_key(company, title, location):
    return db.make_dedup_key(company, title, location)

def js_norm_company(company):
    return db._norm(company)

def js_score(job_json, profile_json):
    job = json.loads(job_json)
    profile = json.loads(profile_json)
    score, reasons = match.score_job(job, profile)
    return json.dumps({"score": score, "reasons": reasons})

def js_tailor(master_json, job_json):
    master = json.loads(master_json)
    job = json.loads(job_json)
    return json.dumps(tailor_rules.tailor(master, job))
`;

const SAMPLE_MASTER = {
  contact: { name: "Alex Rivera", email: "alex@example.com", phone: "", location: "Remote", linkedin: "", github: "", website: "" },
  summary: "Full-stack engineer who enjoys shipping end-to-end features, from API design to the UI that calls them.",
  skills: ["Python", "JavaScript", "TypeScript", "React", "Node.js", "PostgreSQL", "AWS", "Docker", "REST APIs", "Kubernetes", "GraphQL", "SQL"],
  experience: [
    {
      company: "Northwind Labs", title: "Software Engineer", location: "Remote",
      start: "2022-06", end: "Present",
      bullets: [
        "Rebuilt the onboarding flow in React, cutting signup drop-off by 18%.",
        "Designed a Python REST API on AWS handling 3M requests/day with sub-100ms p95 latency.",
        "Migrated batch jobs to Kubernetes, cutting infra cost by 30%.",
        "Mentored two interns through their first production PRs."
      ]
    },
    {
      company: "Campus Dev Club", title: "Project Lead", location: "On campus",
      start: "2020-09", end: "2022-05",
      bullets: [
        "Led a 5-person team building a course-registration tool used by 1,200 students.",
        "Set up CI/CD with GitHub Actions and Docker for the team's four active projects."
      ]
    }
  ],
  projects: [
    { name: "recipe-sync", bullets: [
      "Built a Node.js + PostgreSQL API syncing recipes across devices offline-first.",
      "Wrote a TypeScript CLI for bulk-importing recipes from CSV."
    ] }
  ],
  education: [
    { institution: "State University", degree: "B.S.", field: "Computer Science", year: "2022", detail: "Relevant coursework: Distributed Systems, Databases" }
  ]
};

const SAMPLE_PROFILE = {
  contact: SAMPLE_MASTER.contact,
  target_titles: ["software engineer", "backend engineer", "full stack engineer"],
  seniority_level: 2,
  must_have_skills: ["python", "javascript", "typescript", "react", "node", "rest api", "sql"],
  nice_to_have_skills: ["aws", "docker", "kubernetes", "postgresql", "graphql"],
  dealbreakers: ["security clearance", "10+ years"],
  prefer_remote: true,
  min_score: 40,
};

// Mirrors config.yaml's `filters` block — applied before scoring, same as
// aggregate.py's fetch-time filter, so the app doesn't score (and store)
// every unrelated listing a board publishes.
const SAMPLE_FILTERS = {
  title_include: ["software engineer", "full stack", "backend", "machine learning", "ai engineer", "developer"],
  title_exclude: ["intern", "principal", "director", "vp", "manager", "sales", "recruiter", "marketing", "designer"],
  require_remote: false,
};

// Mirrors config.yaml's board list, minus two slugs confirmed dead this session.
const SAMPLE_BOARDS = [
  { source: "greenhouse", slug: "anthropic", name: "Anthropic" },
  { source: "greenhouse", slug: "databricks", name: "Databricks" },
  { source: "greenhouse", slug: "stripe", name: "Stripe" },
  { source: "greenhouse", slug: "robinhood", name: "Robinhood" },
  { source: "greenhouse", slug: "samsara", name: "Samsara" },
  { source: "greenhouse", slug: "gitlab", name: "GitLab" },
  { source: "lever", slug: "plaid", name: "Plaid" },
  { source: "ashby", slug: "openai", name: "OpenAI" },
  { source: "ashby", slug: "ramp", name: "Ramp" },
  { source: "ashby", slug: "linear", name: "Linear" },
];

// ---------------- localStorage helpers ----------------

function loadJSON(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    return raw ? JSON.parse(raw) : fallback;
  } catch (e) {
    return fallback;
  }
}
function saveJSON(key, value) {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch (e) {
    console.error("localStorage write failed for", key, e);
    setFetchStatus("Storage limit hit — try lowering MAX_STORED_JOBS or clearing old jobs in Status.", true);
  }
}

// ---------------- Pyodide ----------------

let pyodide = null;
let pyReady = null;

function initPyodide() {
  if (!pyReady) {
    pyReady = (async () => {
      pyodide = await loadPyodide();
      pyodide.FS.mkdirTree("/jf/jobflow/sources");
      for (const f of PACKAGE_FILES) {
        const text = await (await fetch("py/" + f)).text();
        pyodide.FS.writeFile("/jf/" + f, text);
      }
      pyodide.runPython(GLUE_SOURCE);
    })();
  }
  return pyReady;
}

function py(name, ...args) {
  return pyodide.globals.get(name)(...args);
}

// ---------------- Utilities ----------------

function esc(s) {
  const d = document.createElement("div");
  d.textContent = s == null ? "" : String(s);
  return d.innerHTML;
}
function sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }

function setFetchStatus(text, isError) {
  const el = document.getElementById("fetchStatus");
  el.textContent = text;
  el.className = "status-line" + (isError ? " error" : "");
}

// ================================================================
// Setup tab
// ================================================================

function renderBoardRows(boards) {
  const wrap = document.getElementById("boardsList");
  wrap.innerHTML = "";
  boards.forEach((b, i) => wrap.appendChild(boardRow(b, i)));
}

function boardRow(board, index) {
  const row = document.createElement("div");
  row.className = "board-row";
  row.dataset.index = index;
  row.innerHTML = `
    <select class="b-source">
      <option value="greenhouse">greenhouse</option>
      <option value="lever">lever</option>
      <option value="ashby">ashby</option>
      <option value="workable">workable</option>
    </select>
    <input class="b-slug" placeholder="board slug" value="${esc(board.slug || "")}">
    <input class="b-name" placeholder="display name (optional)" value="${esc(board.name || "")}">
    <button class="btn btn-sm btn-danger b-remove" type="button">Remove</button>
  `;
  row.querySelector(".b-source").value = board.source || "greenhouse";
  row.querySelector(".b-remove").addEventListener("click", () => row.remove());
  return row;
}

function readBoardsFromDOM() {
  return Array.from(document.querySelectorAll("#boardsList .board-row")).map((row) => ({
    source: row.querySelector(".b-source").value,
    slug: row.querySelector(".b-slug").value.trim(),
    name: row.querySelector(".b-name").value.trim(),
  })).filter((b) => b.slug);
}

function loadSetupUI() {
  const master = loadJSON(LS.master, SAMPLE_MASTER);
  const profile = loadJSON(LS.profile, SAMPLE_PROFILE);
  const boards = loadJSON(LS.boards, SAMPLE_BOARDS);
  const filters = loadJSON(LS.filters, SAMPLE_FILTERS);
  document.getElementById("masterInput").value = JSON.stringify(master, null, 2);
  document.getElementById("profileInput").value = JSON.stringify(profile, null, 2);
  document.getElementById("titleIncludeInput").value = (filters.title_include || []).join("\n");
  document.getElementById("titleExcludeInput").value = (filters.title_exclude || []).join("\n");
  document.getElementById("requireRemoteInput").checked = !!filters.require_remote;
  renderBoardRows(boards);
}

function readFiltersFromDOM() {
  const parseLines = (id) =>
    document.getElementById(id).value.split("\n").map((s) => s.trim()).filter(Boolean);
  return {
    title_include: parseLines("titleIncludeInput"),
    title_exclude: parseLines("titleExcludeInput"),
    require_remote: document.getElementById("requireRemoteInput").checked,
  };
}

function saveSetup() {
  const statusEl = document.getElementById("setupStatus");
  try {
    const master = JSON.parse(document.getElementById("masterInput").value);
    const profile = JSON.parse(document.getElementById("profileInput").value);
    const boards = readBoardsFromDOM();
    const filters = readFiltersFromDOM();
    saveJSON(LS.master, master);
    saveJSON(LS.profile, profile);
    saveJSON(LS.boards, boards);
    saveJSON(LS.filters, filters);
    statusEl.textContent = `Saved. ${boards.length} board(s) configured.`;
    statusEl.className = "status-line";
  } catch (e) {
    statusEl.textContent = "Error: " + e.message;
    statusEl.className = "status-line error";
  }
}

function loadSampleData() {
  saveJSON(LS.master, SAMPLE_MASTER);
  saveJSON(LS.profile, SAMPLE_PROFILE);
  saveJSON(LS.boards, SAMPLE_BOARDS);
  saveJSON(LS.filters, SAMPLE_FILTERS);
  loadSetupUI();
  document.getElementById("setupStatus").textContent = "Sample data loaded and saved.";
}

// Mirrors aggregate.py's title_include/title_exclude/require_remote checks —
// applied before scoring so the app doesn't process (and store) postings the
// CLI would never have kept either.
function passesFilters(job, filters) {
  const title = (job.title || "").toLowerCase();
  const include = filters.title_include || [];
  const exclude = filters.title_exclude || [];
  if (include.length && !include.some((k) => title.includes(k.toLowerCase()))) return false;
  if (exclude.some((k) => title.includes(k.toLowerCase()))) return false;
  if (filters.require_remote && !job.remote) return false;
  return true;
}

// ================================================================
// Jobs tab — fetch / score / list
// ================================================================

async function fetchJobs() {
  const boards = loadJSON(LS.boards, SAMPLE_BOARDS);
  const profile = loadJSON(LS.profile, SAMPLE_PROFILE);
  const filters = loadJSON(LS.filters, SAMPLE_FILTERS);
  const appliedKeys = new Set(loadJSON(LS.appliedKeys, []));
  const blocked = new Set(loadJSON(LS.blockedCompanies, []));
  let jobs = loadJSON(LS.jobs, []);
  const existingKeys = new Set(jobs.map((j) => j.dedup_key));

  if (!boards.length) {
    setFetchStatus("No boards configured — add some in the Setup tab.", true);
    return;
  }

  const btn = document.getElementById("fetchBtn");
  btn.disabled = true;
  let seen = 0, added = 0, dup = 0, filtered = 0;
  const errors = [];

  for (const board of boards) {
    setFetchStatus(`Fetching ${board.source}/${board.slug}…`);
    try {
      const url = py("js_board_url", board.source, board.slug);
      const resp = await fetch(url);
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const dataJson = JSON.stringify(await resp.json());
      const parsed = JSON.parse(py("js_parse", board.source, dataJson, board.name || "", board.slug));

      for (const job of parsed) {
        seen++;
        if (!passesFilters(job, filters)) {
          filtered++;
          continue;
        }
        const key = py("js_dedup_key", job.company, job.title, job.location || "");
        const normCompany = py("js_norm_company", job.company);
        if (appliedKeys.has(key) || existingKeys.has(key) || blocked.has(normCompany)) {
          dup++;
          continue;
        }
        job.description = (job.description || "").slice(0, MAX_DESCRIPTION_CHARS);
        const scored = JSON.parse(py("js_score", JSON.stringify(job), JSON.stringify(profile)));
        job.dedup_key = key;
        job.match_score = scored.score;
        job.match_reasons = scored.reasons;
        job.status = scored.score < (profile.min_score || 0) ? "skipped" : "scored";
        jobs.push(job);
        existingKeys.add(key);
        added++;
      }
    } catch (e) {
      errors.push(`${board.source}/${board.slug}: ${e.message}`);
    }
    await sleep(400);
  }

  let evicted = 0;
  if (jobs.length > MAX_STORED_JOBS) {
    jobs.sort((a, b) => (b.match_score || 0) - (a.match_score || 0));
    evicted = jobs.length - MAX_STORED_JOBS;
    jobs = jobs.slice(0, MAX_STORED_JOBS);
  }
  saveJSON(LS.jobs, jobs);
  btn.disabled = false;
  setFetchStatus(
    `${seen} scanned → ${added} new, ${dup} already known/applied/blocked, ${filtered} filtered out` +
    (evicted ? `, ${evicted} lowest-scoring dropped to stay under this browser's storage limit` : "") +
    (errors.length ? `. ${errors.length} board(s) failed: ${errors.join("; ")}` : "."),
    errors.length > 0 && added === 0
  );
  renderJobs();
  renderStatus();
}

function renderJobs() {
  const jobs = loadJSON(LS.jobs, []);
  const minScore = Number(document.getElementById("minScoreFilter").value || 0);
  const showMode = document.getElementById("showFilter").value; // unapplied | all | applied

  let visible = jobs.filter((j) => (j.match_score || 0) >= minScore);
  if (showMode === "unapplied") visible = visible.filter((j) => j.status !== "applied");
  if (showMode === "applied") visible = visible.filter((j) => j.status === "applied");
  visible = visible.filter((j) => j.status !== "skipped" || showMode === "all");

  visible.sort((a, b) => (b.match_score || 0) - (a.match_score || 0));

  const list = document.getElementById("jobList");
  document.getElementById("jobCount").textContent = `${visible.length} job(s)`;

  if (!visible.length) {
    list.innerHTML = '<div class="empty-state">No jobs match the current filters. Try "Fetch new jobs" or lower the score filter.</div>';
    return;
  }

  list.innerHTML = visible.map((j) => jobCardHTML(j)).join("");

  list.querySelectorAll("[data-action]").forEach((el) => {
    el.addEventListener("click", () => {
      const key = el.closest(".job-card").dataset.key;
      const action = el.dataset.action;
      handleJobAction(key, action);
    });
  });
}

function jobCardHTML(j) {
  const statusClass = j.status === "applied" ? "applied" : j.status === "skipped" ? "skipped" : "new";
  return `
    <div class="job-card" data-key="${esc(j.dedup_key)}">
      <div class="job-score">${Math.round(j.match_score || 0)}</div>
      <div class="job-main">
        <div class="title">${esc(j.title)} — ${esc(j.company)}</div>
        <div class="sub">${esc(j.location || "")}</div>
        <div class="job-tags">
          <span class="status-tag ${statusClass}">${esc(j.status)}</span>
          ${j.remote ? '<span class="chip">remote</span>' : ""}
          <span class="chip">${esc(j.source)}</span>
        </div>
      </div>
      <div class="job-actions">
        <button class="btn btn-sm btn-primary" data-action="tailor">Tailor</button>
        <a class="btn btn-sm btn-ghost" href="${esc(j.url)}" target="_blank" rel="noopener">Open ↗</a>
        <button class="btn btn-sm btn-ghost" data-action="applied">Mark applied</button>
        <button class="btn btn-sm btn-ghost" data-action="skip">Skip</button>
        <button class="btn btn-sm btn-danger" data-action="block">Block company</button>
      </div>
    </div>
  `;
}

function handleJobAction(key, action) {
  const jobs = loadJSON(LS.jobs, []);
  const job = jobs.find((j) => j.dedup_key === key);
  if (!job) return;

  if (action === "tailor") {
    openTailorModal(job);
    return;
  }
  if (action === "applied") {
    job.status = "applied";
    const applied = new Set(loadJSON(LS.appliedKeys, []));
    applied.add(key);
    saveJSON(LS.appliedKeys, Array.from(applied));
  } else if (action === "skip") {
    job.status = "skipped";
  } else if (action === "block") {
    const normCompany = py("js_norm_company", job.company);
    const blocked = new Set(loadJSON(LS.blockedCompanies, []));
    blocked.add(normCompany);
    saveJSON(LS.blockedCompanies, Array.from(blocked));
    jobs.forEach((j) => {
      if (py("js_norm_company", j.company) === normCompany) j.status = "skipped";
    });
  }
  saveJSON(LS.jobs, jobs);
  renderJobs();
  renderStatus();
}

// ================================================================
// Tailor modal
// ================================================================

function openTailorModal(job) {
  const master = loadJSON(LS.master, SAMPLE_MASTER);
  const data = JSON.parse(py("js_tailor", JSON.stringify(master), JSON.stringify(job)));
  const matched = new Set((data.keywords_matched || []).map((s) => s.toLowerCase()));

  const contact = data.contact || {};
  let html = "";
  html += '<button class="close-btn" id="modalClose">&times;</button>';
  html += `<h2 style="margin-top:0;">${esc(job.title)} — ${esc(job.company)}</h2>`;
  html += `<div class="cta-row no-print" style="margin-bottom:16px;">
      <a class="btn btn-ghost" href="${esc(job.url)}" target="_blank" rel="noopener">Open application ↗</a>
      <button class="btn btn-primary" id="printBtn">Print / Save as PDF</button>
    </div>`;

  html += '<div class="contact-card">';
  ["name", "email", "phone", "location", "linkedin", "github", "website"].forEach((f) => {
    if (contact[f]) html += `<div class="row"><span>${f}</span><span>${esc(contact[f])}</span></div>`;
  });
  html += "</div>";

  html += `<span class="result-mode">${esc(data._mode || "rule-based")}</span>`;
  html += '<div><strong style="font-size:0.85rem;">Skills</strong></div><div class="chip-list">';
  (data.skills || []).forEach((s) => {
    const hit = matched.has(s.toLowerCase());
    html += `<span class="chip${hit ? " hit" : ""}">${esc(s)}</span>`;
  });
  html += "</div>";

  (data.experience || []).forEach((e) => {
    html += `<div class="exp-card"><div class="role">${esc(e.title)}, ${esc(e.company)}</div><ul>`;
    (e.bullets || []).forEach((b) => (html += `<li>${esc(b)}</li>`));
    html += "</ul></div>";
  });

  html += `<div style="font-size:0.85rem; color:var(--text-dim); margin-top:6px;">${esc(data.fit_notes || "")}</div>`;
  html += `<details class="raw no-print"><summary>View raw JSON</summary><pre>${esc(JSON.stringify(data, null, 2))}</pre></details>`;

  document.getElementById("modalBody").innerHTML = html;
  document.getElementById("modalOverlay").classList.remove("hidden");
  document.getElementById("modalClose").addEventListener("click", closeModal);
  document.getElementById("printBtn").addEventListener("click", () => window.print());
}

function closeModal() {
  document.getElementById("modalOverlay").classList.add("hidden");
}

// ================================================================
// Status tab
// ================================================================

function renderStatus() {
  const jobs = loadJSON(LS.jobs, []);
  const applied = loadJSON(LS.appliedKeys, []);
  const boards = loadJSON(LS.boards, SAMPLE_BOARDS);
  const tiles = [
    { num: jobs.length, label: "jobs tracked" },
    { num: applied.length, label: "applied" },
    { num: jobs.filter((j) => j.status === "skipped").length, label: "skipped" },
    { num: jobs.filter((j) => j.status === "scored").length, label: "unapplied matches" },
    { num: boards.length, label: "boards configured" },
  ];
  document.getElementById("statTiles").innerHTML = tiles.map(
    (t) => `<div class="stat-tile"><div class="num">${t.num}</div><div class="label">${t.label}</div></div>`
  ).join("");
}

function resetLocalData() {
  if (!confirm("This clears your resume, profile, boards, and job history from this browser. Continue?")) return;
  Object.values(LS).forEach((k) => localStorage.removeItem(k));
  loadSetupUI();
  renderJobs();
  renderStatus();
}

// ================================================================
// Tabs + init
// ================================================================

function switchTab(name) {
  document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === "tab-" + name));
  document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
}

async function main() {
  document.querySelectorAll(".tab-btn").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.tab)));
  document.getElementById("saveSetupBtn").addEventListener("click", saveSetup);
  document.getElementById("loadSampleBtn").addEventListener("click", loadSampleData);
  document.getElementById("addBoardBtn").addEventListener("click", () => {
    document.getElementById("boardsList").appendChild(boardRow({ source: "greenhouse", slug: "", name: "" }, 999));
  });
  document.getElementById("fetchBtn").addEventListener("click", fetchJobs);
  document.getElementById("minScoreFilter").addEventListener("input", renderJobs);
  document.getElementById("showFilter").addEventListener("change", renderJobs);
  document.getElementById("resetBtn").addEventListener("click", resetLocalData);
  document.getElementById("modalOverlay").addEventListener("click", (e) => {
    if (e.target.id === "modalOverlay") closeModal();
  });

  loadSetupUI();
  renderJobs();
  renderStatus();

  await initPyodide();
  document.getElementById("loadingOverlay").style.display = "none";
}

document.addEventListener("DOMContentLoaded", main);
