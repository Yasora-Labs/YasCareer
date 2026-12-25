const state = {
  view: "discover",
  sources: [],
  settings: {
    theme: "dark",
    dir: "ltr",
    default_sync_limit: 25,
    auto_score_on_sync: true,
    onboarding_dismissed: false,
  },
  profile: null,
  cvDesign: null,
  cvIconSvgs: {},
  cvIcons: [],
  webcamStream: null,
  swRegistered: false,
  deferredInstallPrompt: null,
  lastNotifiedId: 0,
};

function setApiReachable(ok) {
  const b = document.getElementById("apiBanner");
  if (b) b.hidden = ok;
}

async function api(path, options = {}) {
  let res;
  try {
    res = await fetch(path, options);
  } catch (err) {
    setApiReachable(false);
    throw new Error("Local server unreachable");
  }
  if (res.status === 503) {
    setApiReachable(false);
    throw new Error("Local server unreachable");
  }
  setApiReachable(true);
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || "Request failed");
  }
  return res.json();
}

function setStatus(id, text, isError = false) {
  const el = document.getElementById(id);
  if (!el) return;
  el.textContent = text;
  el.classList.toggle("text-err", isError);
}

// Escape untrusted values before they enter innerHTML templates.
function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[c]);
}
function safeHref(url) {
  return /^https?:\/\//i.test(String(url || "")) ? esc(url) : "#";
}

function scoreTier(score, verdict) {
  if (verdict === "mismatch" || (typeof score === "number" && score < 45)) return "err";
  if (typeof score === "number" && score >= 70) return "ok";
  return "warn";
}

function formatOpenedAt(isoStr, source) {
  if (!isoStr) return "Opened: unknown";
  const prefix = source === "discovered" ? "Discovered" : "Opened";
  const raw = String(isoStr).trim();
  const display = raw.includes("T") ? raw.replace("T", " ").replace("+00:00", " UTC").slice(0, 20) : raw;
  const parsed = Date.parse(raw);
  if (Number.isNaN(parsed)) return `${prefix}: ${display}`;
  const diffMs = Date.now() - parsed;
  if (diffMs < 0) return `${prefix}: ${display}`;
  const mins = Math.floor(diffMs / 60000);
  const hours = Math.floor(mins / 60);
  const days = Math.floor(hours / 24);
  let rel = "";
  if (mins < 60) rel = `${Math.max(1, mins)}m ago`;
  else if (hours < 48) rel = `${hours}h ago`;
  else rel = `${days}d ago`;
  return `${prefix}: ${display} (${rel})`;
}

function formatSkillMatch(bd) {
  if (!bd || typeof bd !== "object") return "";
  if (bd.skill_match_percent === undefined) return "";
  const pct = Number(bd.skill_match_percent).toFixed(1).replace(/\.0$/, "");
  const m = bd.matched_skills_count;
  const n = bd.required_skills_count;
  if (typeof m === "number" && typeof n === "number" && n > 0) {
    return `Skills ${pct}% (${m}/${n})`;
  }
  return `Skills ${pct}%`;
}

function applyThemeAndDir(theme, dir) {
  const html = document.documentElement;
  html.setAttribute("data-theme", theme);
  html.setAttribute("dir", dir);
  const themeMeta = document.querySelector('meta[name="theme-color"]');
  if (themeMeta) {
    themeMeta.setAttribute("content", theme === "dark" ? "#101116" : "#ffffff");
  }
  const themeBtn = document.getElementById("themeToggle");
  if (themeBtn) themeBtn.textContent = `Theme: ${theme === "dark" ? "Dark" : "Light"}`;
  const setTheme = document.getElementById("setTheme");
  if (setTheme) setTheme.value = theme;
  try {
    localStorage.setItem("yascareer_theme", theme);
    localStorage.setItem("yascareer_dir", dir);
  } catch {
    // Ignore storage quota errors
  }
}

async function refreshBrowserEngineStatus() {
  const el = document.getElementById("browserEngineStatus");
  if (!el) return;
  try {
    const status = await api("/api/browser-engine");
    const obscuraLabel = status.obscura_available ? "obscura detected" : "obscura not found";
    el.textContent = `Active engine: ${status.active_engine} (${obscuraLabel})`;
  } catch {
    el.textContent = "";
  }
}

async function persistSettings(partial) {
  const updated = await api("/api/settings", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(partial),
  });
  state.settings = updated;
  applyThemeAndDir(updated.theme, updated.dir);
  const limitInput = document.getElementById("setSyncLimit");
  const autoScore = document.getElementById("setAutoScore");
  const browserEngine = document.getElementById("setBrowserEngine");
  if (limitInput) limitInput.value = updated.default_sync_limit;
  if (autoScore) autoScore.value = String(updated.auto_score_on_sync);
  if (browserEngine) browserEngine.value = updated.browser_engine || "auto";
  await refreshBrowserEngineStatus();
  return updated;
}

async function loadAi() {
  const info = await api("/api/ai");
  const provider = document.getElementById("aiProvider");
  if (!provider) return;
  const chosen = provider.dataset.touched ? provider.value : info.provider;
  const choices = [["none", "Nothing (off)"], ["ollama", info.ollama.installed ? "Ollama (local)" : "Ollama (not installed)"]]
    .concat(info.clis.map((c) => [c.id, c.available ? c.label : `${c.label} (not installed)`]));
  provider.innerHTML = choices.map(([id, label]) => `<option value="${esc(id)}">${esc(label)}</option>`).join("");
  provider.value = chosen;
  const model = document.getElementById("aiModel");
  if (!provider.dataset.touched) model.value = info.model;
  document.getElementById("aiModels").innerHTML = info.ollama.models.map((m) => `<option value="${esc(m)}"></option>`).join("");

  const box = document.getElementById("aiOllama");
  if (!info.ollama.installed) {
    box.innerHTML = '<p class="muted">Install Ollama first, open it, then reload this page.</p><a class="btn-secondary" href="https://ollama.com/download" target="_blank" rel="noopener">Get Ollama</a>';
    return;
  }
  if (!info.ollama.running) {
    box.innerHTML = '<p class="muted">Ollama is installed but not running. Open the Ollama app, then reload this page.</p>';
    return;
  }
  box.innerHTML = "";
  for (const item of info.ollama.catalog) {
    const row = document.createElement("div");
    row.className = "job-actions";
    const have = info.ollama.models.includes(item.name);
    const progress = info.ollama.pulls[item.name] || "";
    const busy = progress.startsWith("starting") || progress.startsWith("downloading");
    row.innerHTML = `<button class="btn-secondary" type="button">${have ? "Use" : "Install"}</button><span>${esc(item.name)} · ${esc(item.size)} · ${esc(item.note)} ${have ? "· installed" : esc(progress)}</span>`;
    const button = row.querySelector("button");
    button.disabled = busy;
    button.addEventListener("click", async () => {
      if (have) {
        provider.value = "ollama";
        provider.dataset.touched = "1";
        model.value = item.name;
        return;
      }
      await api("/api/ai/pull", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ model: item.name }),
      });
      loadAi();
    });
    box.appendChild(row);
  }
  if (Object.values(info.ollama.pulls).some((p) => p.startsWith("starting") || p.startsWith("downloading"))) {
    setTimeout(loadAi, 3000);
  }
}

document.getElementById("aiProvider")?.addEventListener("change", (event) => {
  event.target.dataset.touched = "1";
  document.getElementById("aiModel").value = "";
});
document.getElementById("aiForm")?.addEventListener("submit", async (event) => {
  event.preventDefault();
  const status = document.getElementById("aiStatus");
  try {
    await api("/api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ai_provider: document.getElementById("aiProvider").value,
        ai_model: document.getElementById("aiModel").value.trim(),
      }),
    });
    status.textContent = "Saved";
  } catch (err) {
    status.textContent = err.message;
  }
});

async function loadSettings() {
  loadAi().catch(() => {});
  try {
    const s = await api("/api/settings");
    state.settings = s;
    applyThemeAndDir(s.theme, s.dir);
    const limitInput = document.getElementById("setSyncLimit");
    const autoScore = document.getElementById("setAutoScore");
    const browserEngine = document.getElementById("setBrowserEngine");
    if (limitInput) limitInput.value = s.default_sync_limit;
    if (autoScore) autoScore.value = String(s.auto_score_on_sync);
    if (browserEngine) browserEngine.value = s.browser_engine || "auto";
    await refreshBrowserEngineStatus();
  } catch {
    const theme = localStorage.getItem("yascareer_theme") || "dark";
    const dir = localStorage.getItem("yascareer_dir") || "ltr";
    applyThemeAndDir(theme, dir);
  }
}

function updatePwaStatus() {
  const el = document.getElementById("pwaStatus");
  if (!el) return;
  const isStandalone =
    window.matchMedia?.("(display-mode: standalone)").matches ||
    window.navigator.standalone === true;
  if (navigator.onLine === false) {
    el.textContent = "Offline · Local shell";
  } else if (isStandalone) {
    el.textContent = "App mode · Standalone";
  } else if (state.swRegistered) {
    el.textContent = "PWA ready · SW active";
  } else if (!("serviceWorker" in navigator)) {
    el.textContent = "Browser mode · No SW";
  } else {
    el.textContent = "Localhost ready";
  }
}

function initPwa() {
  const installBtn = document.getElementById("installAppBtn");
  window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    state.deferredInstallPrompt = event;
    if (installBtn) {
      installBtn.hidden = false;
    }
  });

  if (installBtn) {
    installBtn.addEventListener("click", async () => {
      if (!state.deferredInstallPrompt) {
        setStatus(
          "pwaStatus",
          "Use your browser menu: Install app / Add to Home Screen."
        );
        return;
      }
      state.deferredInstallPrompt.prompt();
      await state.deferredInstallPrompt.userChoice.catch(() => null);
      state.deferredInstallPrompt = null;
      installBtn.hidden = true;
      updatePwaStatus();
    });
  }

  window.addEventListener("appinstalled", () => {
    state.deferredInstallPrompt = null;
    if (installBtn) installBtn.hidden = true;
    updatePwaStatus();
  });

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker
      .register("/sw.js", { scope: "/" })
      .then(() => {
        state.swRegistered = true;
        updatePwaStatus();
      })
      .catch(() => {
        state.swRegistered = false;
        updatePwaStatus();
      });
  } else {
    updatePwaStatus();
  }
}

function updateOfflineBanner() {
  const banner = document.getElementById("offlineBanner");
  if (!banner) return;
  banner.hidden = navigator.onLine !== false;
  updatePwaStatus();
}

function updateOnboardingVisibility(stats) {
  const card = document.getElementById("onboardingCard");
  if (!card) return;
  const hasJobs = (stats?.total_jobs || 0) > 0;
  const hasProfileData =
    Boolean(state.profile?.has_cv_text) || (state.profile?.skills?.length || 0) > 0;
  const dismissed = Boolean(state.settings?.onboarding_dismissed);
  card.hidden = hasJobs || hasProfileData || dismissed;
}

async function refreshStats() {
  let s;
  try {
    s = await api("/api/stats");
  } catch (err) {
    for (const id of ["statActive", "statShortlisted", "statDuplicates", "statApps"]) {
      document.getElementById(id).textContent = "–";
    }
    throw err;
  }
  state.stats = s;
  document.getElementById("statActive").textContent = s.active_jobs;
  document.getElementById("statShortlisted").textContent = s.shortlisted_jobs;
  document.getElementById("statDuplicates").textContent = s.duplicate_jobs;
  document.getElementById("statApps").textContent = s.applications_total;
  updateOnboardingVisibility(s);
  return s;
}

async function loadAnalytics() {
  const funnelEl = document.getElementById("analyticsFunnel");
  const srcEl = document.getElementById("analyticsBySource");
  const ctyEl = document.getElementById("analyticsByCountry");
  const gapsEl = document.getElementById("analyticsMissingSkills");
  if (!funnelEl) return;
  try {
    const data = await api("/api/analytics");
    const f = data.funnel || {};
    const base = Math.max(1, Number(f.discovered || 0));
    const stages = [
      ["Discovered", f.discovered || 0, 100],
      ["Shortlisted", f.shortlisted || 0, f.shortlist_rate || 0],
      ["Drafts / Ready", f.drafts ?? 0, f.draft_rate ?? 0],
      ["Confirmed Sent", f.confirmed_sent || 0, f.confirmed_sent_rate ?? Math.round(((f.confirmed_sent || 0) / base) * 100)],
      ["Interviewing", f.interviewing || 0, f.interview_rate || 0],
      ["Offers", f.offers || 0, f.offer_rate || 0],
    ];
    funnelEl.replaceChildren();
    for (const [label, count, pct] of stages) {
      const item = document.createElement("div");
      item.className = "breakdown-item";
      const head = document.createElement("div");
      head.className = "breakdown-head";
      const sp = document.createElement("span");
      sp.textContent = label;
      const st = document.createElement("strong");
      st.textContent = `${count} (${pct}%)`;
      head.append(sp, st);
      const meter = document.createElement("div");
      meter.className = "meter";
      const fill = document.createElement("div");
      fill.className = `meter-fill tier-${pct >= 40 ? "ok" : pct >= 15 ? "warn" : "err"}`;
      fill.style.width = `${Math.max(0, Math.min(100, Number(pct) || 0))}%`;
      meter.appendChild(fill);
      item.append(head, meter);
      funnelEl.appendChild(item);
    }

    if (srcEl) {
      srcEl.replaceChildren();
      const rows = data.by_source || [];
      if (!rows.length) {
        const p = document.createElement("p");
        p.className = "muted";
        p.textContent = "No source data yet.";
        srcEl.appendChild(p);
      } else {
        for (const r of rows.slice(0, 6)) {
          const line = document.createElement("div");
          line.className = "muted";
          const avg = r.avg_score != null ? ` · avg ${r.avg_score}%` : "";
          line.textContent = `${r.source}: ${r.jobs} jobs${avg} · ${r.applications} apps · ${r.response_rate}% resp`;
          srcEl.appendChild(line);
        }
      }
    }

    if (ctyEl) {
      ctyEl.replaceChildren();
      const rows = data.by_country || [];
      if (!rows.length) {
        const p = document.createElement("p");
        p.className = "muted";
        p.textContent = "No country data yet.";
        ctyEl.appendChild(p);
      } else {
        for (const r of rows.slice(0, 6)) {
          const line = document.createElement("div");
          line.className = "muted";
          const avg = r.avg_score != null ? ` · avg ${r.avg_score}%` : "";
          line.textContent = `${r.country}: ${r.jobs} jobs${avg} · ${r.applications} apps · ${r.offers} offers`;
          ctyEl.appendChild(line);
        }
      }
    }

    if (gapsEl) {
      gapsEl.replaceChildren();
      const gaps = data.top_missing_skills || [];
      if (gaps.length) {
        const lbl = document.createElement("span");
        lbl.className = "muted";
        lbl.textContent = "Top skill gaps:";
        gapsEl.appendChild(lbl);
        for (const g of gaps.slice(0, 8)) {
          const pill = document.createElement("span");
          pill.className = g.shortlisted_count > 0 ? "pill pill-warn" : "pill";
          pill.textContent = `${g.skill} (${g.count})`;
          gapsEl.appendChild(pill);
        }
      }
    }
  } catch {
    // ignore
  }
}

async function openInterviewPrepDialog(jobId, applicationId = null) {
  const dialog = document.getElementById("detailDialog");
  const titleEl = document.getElementById("dialogTitle");
  const bodyEl = document.getElementById("dialogBody");
  if (!dialog || !titleEl || !bodyEl) return;

  titleEl.textContent = "Preparing interview brief...";
  bodyEl.innerHTML = '<p class="muted">Analyzing job description, company, and your verified CV facts...</p>';
  if (typeof dialog.showModal === "function") dialog.showModal();
  else dialog.setAttribute("open", "");

  try {
    const prep = await api(`/api/jobs/${encodeURIComponent(jobId)}/interview-prep`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ application_id: applicationId }),
    });
    const b = prep.brief || {};
    titleEl.textContent = `Interview Prep — ${prep.role_title} at ${prep.company}`;
    bodyEl.replaceChildren();

    const meta = document.createElement("div");
    meta.className = "job-meta";
    const langPill = document.createElement("span");
    langPill.className = "pill pill-accent";
    langPill.textContent = `Language: ${(prep.language || "en").toUpperCase()}`;
    const atsPill = document.createElement("span");
    atsPill.className = "pill pill-ok";
    atsPill.textContent = `ATS ${b.ats_score ?? "-"}% · Keywords ${b.keyword_match_percent ?? "-"}%`;
    meta.append(langPill, atsPill);
    bodyEl.appendChild(meta);

    const addSection = (heading, items, emptyText) => {
      const box = document.createElement("div");
      box.className = "sub-card";
      const h = document.createElement("strong");
      h.textContent = heading;
      box.appendChild(h);
      if (Array.isArray(items) && items.length) {
        const ul = document.createElement("ul");
        ul.className = "history-list";
        for (const it of items) {
          const li = document.createElement("li");
          li.textContent = typeof it === "string" ? it : `${it.skill}: ${it.snippet}`;
          ul.appendChild(li);
        }
        box.appendChild(ul);
      } else {
        const p = document.createElement("p");
        p.className = "muted";
        p.textContent = emptyText;
        box.appendChild(p);
      }
      bodyEl.appendChild(box);
    };

    addSection("Verified strengths to highlight", b.strengths, "Review your profile skills.");
    addSection("Core gaps to prepare talking points for", b.gaps_to_address, "No core gaps detected.");
    addSection("Likely interview questions", b.questions_to_prepare, "No questions generated.");
    addSection("Company & role checklist", b.company_checklist, "No checklist items.");

    const pre = document.createElement("pre");
    pre.className = "preview-box";
    pre.textContent = prep.brief_markdown || "";
    bodyEl.appendChild(pre);
    loadNotifications().catch(() => {});
  } catch (err) {
    titleEl.textContent = "Interview Prep";
    bodyEl.innerHTML = "";
    const p = document.createElement("p");
    p.className = "text-err";
    p.textContent = `Could not prepare interview brief: ${err.message}`;
    bodyEl.appendChild(p);
  }
}

function openJobDialog(job) {
  const dialog = document.getElementById("detailDialog");
  const titleEl = document.getElementById("dialogTitle");
  const bodyEl = document.getElementById("dialogBody");
  if (!dialog || !titleEl || !bodyEl) return;

  titleEl.textContent = `${job.title} — ${job.company}`;
  bodyEl.innerHTML = "";

  const meta = document.createElement("div");
  meta.className = "job-meta";
  meta.textContent = `${job.location || "Location unspecified"} · ${job.work_model} · ${formatOpenedAt(job.opened_at, job.opened_at_source)} · Canonical: ${job.canonical_url}`;
  bodyEl.appendChild(meta);

  if (job.score_breakdown && typeof job.score_breakdown === "object") {
    const bdTitle = document.createElement("strong");
    const skillInfo = formatSkillMatch(job.score_breakdown).replace(/^Skills /, "Required skills ");
    const mustPct =
      job.score_breakdown.must_have_match_percent !== undefined
        ? ` · Core requirements ${job.score_breakdown.must_have_match_percent}%`
        : "";
    bdTitle.textContent = `Match breakdown (${Math.round(job.score || 0)}% · ${job.score_breakdown.verdict || ""}${skillInfo ? " · " + skillInfo : ""}${mustPct})`;
    bodyEl.appendChild(bdTitle);

    const extraPills = document.createElement("div");
    extraPills.className = "job-meta";
    const cefr = job.score_breakdown.cefr_requirements || {};
    for (const [lang, lvl] of Object.entries(cefr)) {
      const p = document.createElement("span");
      p.className = "pill pill-accent";
      p.textContent = `Lang ${lang.toUpperCase()}: ${lvl}`;
      extraPills.appendChild(p);
    }
    if (job.score_breakdown.years_experience) {
      const p = document.createElement("span");
      p.className = "pill";
      p.textContent = `${job.score_breakdown.years_experience}+ yrs exp`;
      extraPills.appendChild(p);
    }
    if (job.score_breakdown.normalized_salary) {
      const p = document.createElement("span");
      p.className = "pill pill-ok";
      const amt = Number(job.score_breakdown.normalized_salary).toLocaleString("en-US");
      p.textContent = `Est. ~${amt} ${job.score_breakdown.normalized_currency || "EUR"}`;
      p.title = "Normalized salary estimate from listing (upper bound when a range is given).";
      extraPills.appendChild(p);
    }
    if (extraPills.childNodes.length) bodyEl.appendChild(extraPills);

    const grid = document.createElement("div");
    grid.className = "breakdown-grid";
    const subBreakdown = job.score_breakdown.breakdown || job.score_breakdown;
    for (const [key, val] of Object.entries(subBreakdown)) {
      const item = document.createElement("div");
      item.className = "breakdown-item";
      const head = document.createElement("div");
      head.className = "breakdown-head";
      const label = document.createElement("span");
      if (key === "skills") {
        label.textContent = "profile skills";
        label.title =
          "Share of your profile skills found in this role (header Required skills % measures job requirements matched).";
      } else {
        label.textContent = key.replace(/_/g, " ");
      }
      const detail = document.createElement("strong");
      if (typeof val === "number") {
        detail.textContent = `${val}%`;
        head.append(label, detail);
        const meter = document.createElement("div");
        meter.className = "meter";
        const fill = document.createElement("div");
        fill.className = `meter-fill tier-${scoreTier(val, "")}`;
        fill.style.width = `${Math.max(0, Math.min(100, val))}%`;
        meter.appendChild(fill);
        item.append(head, meter);
      } else {
        detail.textContent = Array.isArray(val) ? (val.length ? val.join(", ") : "None") : String(val ?? "");
        head.append(label, detail);
        item.appendChild(head);
      }
      grid.appendChild(item);
    }
    bodyEl.appendChild(grid);

    const mustMissing = job.score_breakdown.missing_must_have || [];
    const niceMissing = job.score_breakdown.missing_nice_to_have || [];
    if (mustMissing.length) {
      const gaps = document.createElement("p");
      gaps.className = "muted";
      gaps.textContent = `Core missing ATS keywords: ${mustMissing.join(", ")}`;
      bodyEl.appendChild(gaps);
    }
    if (niceMissing.length) {
      const nice = document.createElement("p");
      nice.className = "muted";
      nice.textContent = `Optional missing keywords: ${niceMissing.join(", ")}`;
      bodyEl.appendChild(nice);
    }
    if (!mustMissing.length && Array.isArray(job.score_breakdown.missing_skills) && job.score_breakdown.missing_skills.length) {
      const gaps = document.createElement("p");
      gaps.className = "muted";
      gaps.textContent = `Missing ATS keywords: ${job.score_breakdown.missing_skills.join(", ")}`;
      bodyEl.appendChild(gaps);
    }
    if (Array.isArray(job.score_breakdown.cv_evidence) && job.score_breakdown.cv_evidence.length) {
      const evWrap = document.createElement("details");
      evWrap.className = "history";
      const evSum = document.createElement("summary");
      evSum.textContent = `CV screening evidence (${job.score_breakdown.cv_evidence.length} matched)`;
      const evList = document.createElement("ul");
      evList.className = "history-list";
      for (const ev of job.score_breakdown.cv_evidence) {
        const li = document.createElement("li");
        li.textContent = `${ev.skill}: ${ev.snippet}`;
        evList.appendChild(li);
      }
      evWrap.append(evSum, evList);
      bodyEl.appendChild(evWrap);
    }
  }

  const atsActions = document.createElement("div");
  atsActions.className = "job-actions";
  const preparePackBtn = document.createElement("button");
  preparePackBtn.type = "button";
  preparePackBtn.className = "btn-primary";
  preparePackBtn.textContent = "Prepare tailored CV & Cover Letter";
  const prepIvBtn = document.createElement("button");
  prepIvBtn.type = "button";
  prepIvBtn.className = "btn-secondary";
  prepIvBtn.textContent = "Prepare for interview";
  const tailorBtn = document.createElement("button");
  tailorBtn.type = "button";
  tailorBtn.className = "btn-ghost";
  tailorBtn.textContent = "Tailor CV only";
  const tailorStatus = document.createElement("div");
  tailorStatus.className = "status-line";
  const tailorPreview = document.createElement("div");

  prepIvBtn.addEventListener("click", () => openInterviewPrepDialog(job.id));

  preparePackBtn.addEventListener("click", async () => {
    preparePackBtn.disabled = true;
    tailorStatus.textContent = "Adjusting bilingual CV & cover letter to job description...";
    try {
      const pack = await api(`/api/jobs/${job.id}/prepare-pack`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      const rev = pack.cv_revision;
      const appObj = pack.application;
      const score = pack.ats_audit?.ats_score ?? "-";
      tailorStatus.textContent = `Saved adjusted CV & cover letter (Application #${appObj.id}, ATS ${score}%).`;
      tailorPreview.innerHTML = "";
      const dlRow = document.createElement("div");
      dlRow.className = "job-actions";
      const dlVis = document.createElement("a");
      dlVis.className = "btn-secondary";
      dlVis.href = `/api/cv/revisions/${encodeURIComponent(rev.id)}/export.visual.html`;
      dlVis.target = "_blank";
      dlVis.rel = "noopener noreferrer";
      dlVis.textContent = "Visual CV (A4)";
      const dlVisLet = document.createElement("a");
      dlVisLet.className = "btn-secondary";
      dlVisLet.href = `/api/applications/${encodeURIComponent(appObj.id)}/cover-letter.visual.html`;
      dlVisLet.target = "_blank";
      dlVisLet.rel = "noopener noreferrer";
      dlVisLet.textContent = "Visual Letter (A4)";
      const dlPdf = document.createElement("a");
      dlPdf.className = "btn-secondary";
      dlPdf.href = `/api/cv/revisions/${encodeURIComponent(rev.id)}/export.pdf`;
      dlPdf.setAttribute("download", `yascareer-cv-revision-${rev.id}.pdf`);
      dlPdf.textContent = "CV (PDF)";
      const dlDocx = document.createElement("a");
      dlDocx.className = "btn-secondary";
      dlDocx.href = `/api/cv/revisions/${encodeURIComponent(rev.id)}/export.docx`;
      dlDocx.setAttribute("download", `yascareer-cv-revision-${rev.id}.docx`);
      dlDocx.textContent = "CV (DOCX)";
      const dlMd = document.createElement("a");
      dlMd.className = "btn-ghost";
      dlMd.href = `/api/applications/${encodeURIComponent(appObj.id)}/export`;
      dlMd.setAttribute("target", "_blank");
      dlMd.textContent = "Export Full Pack (Markdown)";
      dlRow.append(dlVis, dlVisLet, dlPdf, dlDocx, dlMd);
      const clPre = document.createElement("pre");
      clPre.className = "preview-box";
      clPre.textContent = appObj.cover_letter_draft || "";
      tailorPreview.append(dlRow, clPre);
      await Promise.all([loadCvRevisions(), loadApplications(), loadAnalytics(), refreshStats(), loadNotifications()]);
    } catch (err) {
      tailorStatus.textContent = `Prepare failed: ${err.message}`;
      tailorStatus.classList.add("text-err");
    } finally {
      preparePackBtn.disabled = false;
    }
  });

  tailorBtn.addEventListener("click", async () => {
    tailorBtn.disabled = true;
    tailorStatus.textContent = "Building grounded ATS CV...";
    try {
      const rev = await api(`/api/jobs/${job.id}/tailor-cv`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      const score = rev.ats_audit?.ats_score ?? "-";
      tailorStatus.textContent = `Saved grounded ATS CV (ATS score: ${score}%).`;
      tailorPreview.innerHTML = "";
      const dlRow = document.createElement("div");
      dlRow.className = "job-actions";
      const dlVis = document.createElement("a");
      dlVis.className = "btn-secondary";
      dlVis.href = `/api/cv/revisions/${encodeURIComponent(rev.id)}/export.visual.html`;
      dlVis.target = "_blank";
      dlVis.rel = "noopener noreferrer";
      dlVis.textContent = "Visual A4";
      const dlPdf = document.createElement("a");
      dlPdf.className = "btn-secondary";
      dlPdf.href = `/api/cv/revisions/${encodeURIComponent(rev.id)}/export.pdf`;
      dlPdf.setAttribute("download", `yascareer-cv-revision-${rev.id}.pdf`);
      dlPdf.textContent = "Download PDF";
      const dlDocx = document.createElement("a");
      dlDocx.className = "btn-secondary";
      dlDocx.href = `/api/cv/revisions/${encodeURIComponent(rev.id)}/export.docx`;
      dlDocx.setAttribute("download", `yascareer-cv-revision-${rev.id}.docx`);
      dlDocx.textContent = "Download DOCX";
      const dlMd = document.createElement("a");
      dlMd.className = "btn-ghost";
      dlMd.href = `/api/cv/revisions/${encodeURIComponent(rev.id)}/export.md`;
      dlMd.setAttribute("download", `yascareer-cv-revision-${rev.id}.md`);
      dlMd.textContent = "Download Markdown";
      dlRow.append(dlVis, dlPdf, dlDocx, dlMd);
      const pre = document.createElement("pre");
      pre.className = "preview-box";
      pre.textContent = rev.tailored_text || "";
      tailorPreview.append(dlRow, pre);
      loadCvRevisions().catch(() => {});
    } catch (err) {
      tailorStatus.textContent = `Tailor failed: ${err.message}`;
      tailorStatus.classList.add("text-err");
    } finally {
      tailorBtn.disabled = false;
    }
  });
  atsActions.append(preparePackBtn, prepIvBtn, tailorBtn);
  bodyEl.append(atsActions, tailorStatus, tailorPreview);

  const desc = document.createElement("p");
  desc.textContent = job.description || "No description provided.";
  bodyEl.appendChild(desc);

  if (typeof dialog.showModal === "function") {
    dialog.showModal();
  } else {
    dialog.setAttribute("open", "");
  }
}

async function loadDigest() {
  const card = document.getElementById("digestCard");
  const summaryEl = document.getElementById("digestSummary");
  if (!card || !summaryEl) return;
  try {
    const d = await api("/api/digest?hours=24");
    if (d.new_jobs_count > 0 || (d.recent_runs && d.recent_runs.length)) {
      card.hidden = false;
      const lastRun = d.recent_runs?.[0]?.summary ? ` · Last Autopilot: ${d.recent_runs[0].summary}` : "";
      summaryEl.textContent = `${d.new_jobs_count} new active job(s) discovered in the last ${d.window_hours}h${lastRun}`;
    } else {
      card.hidden = true;
    }
  } catch {
    card.hidden = true;
  }
}

function renderJobCards(list, jobs) {
  list.innerHTML = "";
  for (const job of jobs) {
    const card = document.createElement("article");
    card.className = "job-card glass-surface";
    const salaryText = job.salary_min
      ? `${job.salary_min} ${job.salary_currency || ""}`
      : "Salary undisclosed";
    const hasScore = job.score !== null && job.score !== undefined;
    const scoreText = hasScore ? `Match ${Math.round(job.score)}%` : "Unscored";
    const tier = hasScore ? scoreTier(job.score, job.score_breakdown?.verdict) : "";
    const scoreClass = tier ? `pill pill-${tier}` : "pill";
    const dotClass = tier && tier !== "ok" ? `dot dot-${tier}` : "dot";
    const skillLabel = formatSkillMatch(job.score_breakdown);
    const skillPctNum = Number(job.score_breakdown?.skill_match_percent ?? 0);
    const skillClass = skillPctNum >= 70 ? "pill pill-accent" : "pill";
    const skillBadge = skillLabel ? `<span class="${skillClass}">${esc(skillLabel)}</span>` : "";
    const openedBadge = `<span class="pill">${esc(formatOpenedAt(job.opened_at, job.opened_at_source))}</span>`;
    const dupBadge = job.duplicate_of_id
      ? `<span class="pill">Duplicate of #${esc(job.duplicate_of_id)}</span>`
      : "";

    card.innerHTML = `
        <div class="job-header">
          <div>
            <h3 class="job-title"></h3>
            <div class="job-meta">
              <span></span>
              <span class="pill"></span>
              <span class="pill"></span>
              <span class="pill">${esc(salaryText)}</span>
              ${skillBadge}
              ${openedBadge}
              ${dupBadge}
            </div>
          </div>
          <span class="${scoreClass}"><span class="${dotClass}"></span>${esc(scoreText)}</span>
        </div>
        <div class="job-actions">
          <button class="btn-secondary" data-action="details" type="button"><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8v.01"/></svg>Details &amp; score</button>
          <button class="btn-secondary" data-action="shortlist" type="button"><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="m5 12 4.5 4.5L19 7"/></svg>${job.shortlisted ? "Shortlisted" : "Shortlist"}</button>
          <button class="btn-secondary" data-action="interview-prep" type="button">Prepare for interview</button>
          <button class="btn-primary" data-action="draft" type="button"><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="M7 3h7l5 5v13a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1Z"/><path d="M14 3v5h5"/></svg>Prepare tailored CV &amp; letter</button>
          <button class="btn-ghost" data-action="dismiss" type="button">Dismiss</button>
          <button class="btn-ghost" data-action="block-company" type="button">Block company</button>
          <a class="btn-ghost" href="${safeHref(job.canonical_url)}" target="_blank" rel="noopener noreferrer">Open source</a>
        </div>
      `;
    card.querySelector(".job-title").textContent = job.title;
    const metaSpans = card.querySelectorAll(".job-meta > span");
    metaSpans[0].textContent = `${job.company} · ${job.location || "Location unspecified"}`;
    metaSpans[1].textContent = job.work_model;
    metaSpans[2].textContent = job.source_name || "Local";

    card.querySelector('[data-action="details"]').addEventListener("click", () => {
      openJobDialog(job);
    });
    card.querySelector('[data-action="interview-prep"]').addEventListener("click", () => {
      openInterviewPrepDialog(job.id);
    });
    card.querySelector('[data-action="shortlist"]').addEventListener("click", async () => {
      await api(`/api/jobs/${job.id}/shortlist?shortlisted=${!job.shortlisted}`, { method: "POST" });
      await Promise.all([loadJobs(), refreshStats()]);
    });
    card.querySelector('[data-action="draft"]').addEventListener("click", async () => {
      await api(`/api/jobs/${job.id}/prepare-pack`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      await Promise.all([loadApplications(), loadAnalytics(), loadCvRevisions(), refreshStats(), loadNotifications()]);
      switchView("applications");
    });
    card.querySelector('[data-action="dismiss"]').addEventListener("click", async () => {
      await api(`/api/jobs/${job.id}/dismiss`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reason: "not_relevant", block_company: false }),
      });
      await Promise.all([loadJobs(), refreshStats()]);
    });
    card.querySelector('[data-action="block-company"]').addEventListener("click", async () => {
      await api(`/api/jobs/${job.id}/dismiss`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reason: "blocked_company", block_company: true }),
      });
      await Promise.all([loadJobs(), refreshStats(), loadBlockedCompanies()]);
    });
    list.appendChild(card);
  }
}

function hideLiveSearchPanel() {
  const panel = document.getElementById("liveSearchPanel");
  if (!panel) return;
  panel.hidden = true;
  panel.replaceChildren();
}

function showLiveSearchPrompt(q, country) {
  const panel = document.getElementById("liveSearchPanel");
  if (!panel) return;
  panel.replaceChildren();
  const row = document.createElement("div");
  row.className = "live-search-header";
  const text = document.createElement("span");
  text.className = "muted";
  const label = [q ? `"${q}"` : "", country ? `in ${country}` : ""].filter(Boolean).join(" ");
  text.textContent = label
    ? `No local match for ${label}. Search authorized public job boards live?`
    : "No local matches found. Search authorized public job boards live?";
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "btn-primary";
  btn.id = "liveSearchPromptBtn";
  btn.textContent = "Search live now";
  btn.addEventListener("click", () => searchJobsLive());
  row.append(text, btn);
  panel.appendChild(row);
  panel.hidden = false;
}

function renderLiveSearchSummary(res) {
  const panel = document.getElementById("liveSearchPanel");
  if (!panel) return;
  panel.replaceChildren();
  const header = document.createElement("div");
  header.className = "live-search-header";
  const title = document.createElement("strong");
  const scope = [res.query ? `"${res.query}"` : "", res.country ? `(${res.country})` : ""]
    .filter(Boolean)
    .join(" ");
  title.textContent = `Live search ${scope}: ${res.fetched} fetched, ${res.matched} matched, ${res.added} new`;
  const dismiss = document.createElement("button");
  dismiss.type = "button";
  dismiss.className = "btn-ghost";
  dismiss.textContent = "Hide";
  dismiss.addEventListener("click", hideLiveSearchPanel);
  header.append(title, dismiss);
  panel.appendChild(header);

  const pills = document.createElement("div");
  pills.className = "live-search-sources";
  for (const src of res.sources || []) {
    const pill = document.createElement("span");
    pill.className = src.status === "ok" ? "pill pill-ok" : "pill pill-warn";
    pill.textContent =
      src.status === "ok"
        ? `${src.name}: ${src.fetched} fetched · ${src.matched} matched · ${src.added} new`
        : `${src.name}: ${src.status}`;
    pills.appendChild(pill);
  }
  panel.appendChild(pills);

  if (Array.isArray(res.errors) && res.errors.length) {
    const errBox = document.createElement("div");
    errBox.className = "live-search-errors";
    errBox.textContent = res.errors.join(" | ");
    panel.appendChild(errBox);
  }
  panel.hidden = false;
}

async function searchJobsLive() {
  const q = document.getElementById("searchQuery").value.trim();
  const wm = document.getElementById("filterWorkModel").value;
  const country = document.getElementById("filterCountry").value.trim();
  if (!q && !country) {
    setStatus("jobsStatus", "Enter a keyword or country before searching live.", true);
    hideLiveSearchPanel();
    return;
  }
  const btn = document.getElementById("searchLiveBtn");
  const promptBtn = document.getElementById("liveSearchPromptBtn");
  const list = document.getElementById("jobsList");
  const limit = state.settings?.default_sync_limit || 25;
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Searching live...";
  }
  if (promptBtn) promptBtn.disabled = true;
  list.setAttribute("aria-busy", "true");
  setStatus("jobsStatus", "Searching Bundesagentur, Arbeitnow, and Remotive live...");
  try {
    const res = await api("/api/jobs/live-search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query: q, country, work_model: wm, limit }),
    });
    renderLiveSearchSummary(res);
    const jobs = Array.isArray(res.jobs) ? res.jobs : [];
    if (!jobs.length) {
      list.innerHTML = "";
      setStatus(
        "jobsStatus",
        res.errors?.length
          ? `No live jobs returned (${res.errors.length} source error${res.errors.length === 1 ? "" : "s"}).`
          : `No live matches found across ${res.sources?.length || 0} authorized sources.`
      );
    } else {
      renderJobCards(list, jobs);
      setStatus(
        "jobsStatus",
        `Showing ${jobs.length} jobs (${res.added} added live, ${res.duplicates} duplicates)`
      );
    }
    await Promise.all([refreshStats(), loadSources(), loadDigest()]);
  } catch (err) {
    setStatus("jobsStatus", `Live search failed: ${err.message}`, true);
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "Search live";
    }
    if (promptBtn) promptBtn.disabled = false;
    list.removeAttribute("aria-busy");
  }
}

async function loadJobs() {
  const list = document.getElementById("jobsList");
  list.setAttribute("aria-busy", "true");
  setStatus("jobsStatus", "Loading jobs...");

  const q = document.getElementById("searchQuery").value.trim();
  const wm = document.getElementById("filterWorkModel").value;
  const country = document.getElementById("filterCountry").value.trim();
  const sort = document.getElementById("filterSort")?.value || "score";
  const shortlisted = document.getElementById("filterShortlist").checked;
  const includeDup = document.getElementById("filterDuplicates").checked;

  const params = new URLSearchParams({
    query: q,
    work_model: wm,
    country,
    sort,
    shortlisted_only: String(shortlisted),
    include_duplicates: String(includeDup),
  });

  try {
    const jobs = await api(`/api/jobs?${params.toString()}`);

    if (!jobs.length) {
      list.innerHTML = "";
      const filtered = Boolean(q || wm || country || shortlisted || includeDup);
      const total = state.stats?.total_jobs || 0;
      setStatus(
        "jobsStatus",
        filtered && total > 0
          ? `No jobs match the current filters (${total} jobs are stored). Clear the filters or search live.`
          : "No jobs in the local database yet. Load the synthetic demo, sync a feed, or search live."
      );
      if (q || country) {
        showLiveSearchPrompt(q, country);
      } else {
        hideLiveSearchPanel();
      }
      return;
    }
    hideLiveSearchPanel();
    setStatus("jobsStatus", `Showing ${jobs.length} jobs`);
    renderJobCards(list, jobs);
  } catch (err) {
    setStatus("jobsStatus", `Failed to load jobs: ${err.message}`, true);
  } finally {
    list.removeAttribute("aria-busy");
  }
}

async function loadProfile() {
  const p = await api("/api/profile");
  state.profile = p;
  document.getElementById("profName").value = p.display_name || "";
  document.getElementById("profHeadline").value = p.headline || "";
  document.getElementById("profSkills").value = (p.skills || []).join(", ");
  document.getElementById("profLanguages").value = (p.languages || []).join(", ");
  document.getElementById("profRemoteRule").value = p.remote_rule || "remote_only";
  document.getElementById("profCountry").value = p.country || "DE";
  document.getElementById("profTravel").value = p.max_travel_percent ?? 0;
  document.getElementById("profSalary").value = p.salary_min ?? "";

  const stacksEl = document.getElementById("detectedStacks");
  if (stacksEl) {
    stacksEl.replaceChildren();
    const stacks = p.detected_stacks || [];
    if (stacks.length) {
      const lbl = document.createElement("span");
      lbl.className = "muted";
      lbl.textContent = "Detected stacks:";
      stacksEl.appendChild(lbl);
      for (const st of stacks) {
        const pill = document.createElement("span");
        pill.className = "pill pill-accent";
        pill.textContent = st.stack;
        stacksEl.appendChild(pill);
      }
    }
  }

  const sec = p.cv_sections || {};
  const setLines = (id, val) => {
    const el = document.getElementById(id);
    if (!el) return;
    el.value = Array.isArray(val) ? val.join("\n") : (val || "");
  };
  setLines("secSummary", sec.summary || p.summary || "");
  setLines("secContact", sec.contact || []);
  setLines("secExperience", sec.experience || []);
  setLines("secProjects", sec.projects || []);
  setLines("secEducation", sec.education || []);
  setLines("secCertifications", sec.certifications || []);
  renderCvStudioPreview();
}

const CV_LABELS = {
  en: {
    contact: "Contact",
    summary: "Summary",
    skills: "Skills",
    experience: "Experience",
    projects: "Projects",
    education: "Education",
    certifications: "Certifications",
    languages: "Languages",
  },
  de: {
    contact: "Kontakt",
    summary: "Kurzprofil",
    skills: "Kenntnisse",
    experience: "Berufserfahrung",
    projects: "Projekte",
    education: "Ausbildung",
    certifications: "Zertifikate",
    languages: "Sprachen",
  },
};

function currentStudioSections() {
  const splitLines = (id) =>
    (document.getElementById(id)?.value || "")
      .split("\n")
      .map((s) => s.trim())
      .filter(Boolean);
  const splitCsv = (id) =>
    (document.getElementById(id)?.value || "")
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
  return {
    display_name: (document.getElementById("profName")?.value || state.profile?.display_name || "Candidate").trim(),
    headline: (document.getElementById("profHeadline")?.value || state.profile?.headline || "").trim(),
    summary: (document.getElementById("secSummary")?.value || "").trim(),
    contact: splitLines("secContact"),
    skills: splitCsv("profSkills"),
    experience: splitLines("secExperience"),
    projects: splitLines("secProjects"),
    education: splitLines("secEducation"),
    certifications: splitLines("secCertifications"),
    languages: splitCsv("profLanguages"),
  };
}

function renderCvStudioSectionControls() {
  const container = document.getElementById("cvSectionsOrderList");
  const d = state.cvDesign;
  if (!container || !d) return;
  container.replaceChildren();
  const order = d.section_order || [];
  const sidebarSet = new Set(d.sidebar_sections || []);
  const icons = state.cvIcons.length ? state.cvIcons : ["user", "briefcase", "sparkles", "code", "graduation", "award", "globe", "none"];

  order.forEach((secKey, idx) => {
    const row = document.createElement("div");
    row.className = "cv-section-row";

    const name = document.createElement("span");
    name.className = "cv-section-name";
    name.textContent = secKey.charAt(0).toUpperCase() + secKey.slice(1);

    const controls = document.createElement("div");
    controls.className = "cv-section-controls";

    const upBtn = document.createElement("button");
    upBtn.type = "button";
    upBtn.className = "btn-ghost";
    upBtn.textContent = "↑";
    upBtn.setAttribute("aria-label", `Move ${secKey} up`);
    upBtn.disabled = idx === 0;
    upBtn.addEventListener("click", () => {
      if (idx <= 0) return;
      const copy = [...order];
      [copy[idx - 1], copy[idx]] = [copy[idx], copy[idx - 1]];
      d.section_order = copy;
      renderCvStudioSectionControls();
      renderCvStudioPreview();
    });

    const downBtn = document.createElement("button");
    downBtn.type = "button";
    downBtn.className = "btn-ghost";
    downBtn.textContent = "↓";
    downBtn.setAttribute("aria-label", `Move ${secKey} down`);
    downBtn.disabled = idx === order.length - 1;
    downBtn.addEventListener("click", () => {
      if (idx >= order.length - 1) return;
      const copy = [...order];
      [copy[idx + 1], copy[idx]] = [copy[idx], copy[idx + 1]];
      d.section_order = copy;
      renderCvStudioSectionControls();
      renderCvStudioPreview();
    });

    const colSel = document.createElement("select");
    colSel.setAttribute("aria-label", `${secKey} column`);
    for (const [val, lbl] of [["main", "Main"], ["sidebar", "Sidebar"]]) {
      const opt = document.createElement("option");
      opt.value = val;
      opt.textContent = lbl;
      opt.selected = val === (sidebarSet.has(secKey) ? "sidebar" : "main");
      colSel.appendChild(opt);
    }
    colSel.addEventListener("change", () => {
      const set = new Set(d.sidebar_sections || []);
      if (colSel.value === "sidebar") set.add(secKey);
      else set.delete(secKey);
      d.sidebar_sections = Array.from(set);
      renderCvStudioPreview();
    });

    const iconSel = document.createElement("select");
    iconSel.setAttribute("aria-label", `${secKey} icon`);
    const curIcon = (d.section_icons || {})[secKey] || "none";
    for (const ic of icons) {
      const opt = document.createElement("option");
      opt.value = ic;
      opt.textContent = `Icon: ${ic}`;
      opt.selected = ic === curIcon;
      iconSel.appendChild(opt);
    }
    iconSel.addEventListener("change", () => {
      d.section_icons = { ...(d.section_icons || {}), [secKey]: iconSel.value };
      renderCvStudioPreview();
    });

    controls.append(upBtn, downBtn, colSel, iconSel);
    row.append(name, controls);
    container.appendChild(row);
  });
}

function renderCvStudioPreview() {
  const host = document.getElementById("cvStudioPreview");
  const d = state.cvDesign;
  if (!host || !d) return;

  const sections = currentStudioSections();
  const lang = d.language === "de" ? "de" : "en";
  const labels = CV_LABELS[lang] || CV_LABELS.en;
  const icons = d.section_icons || {};

  const renderBlock = (key) => {
    const svg = state.cvIconSvgs[icons[key] || "none"] || "";
    const iconHtml = svg ? `<span class="cv-icon">${svg}</span>` : "";
    const label = esc(labels[key] || key);
    if (key === "summary") {
      if (!sections.summary) return "";
      return `<section class="cv-block"><h2>${iconHtml}${label}</h2><p>${esc(sections.summary)}</p></section>`;
    }
    if (key === "skills" || key === "languages") {
      const items = sections[key] || [];
      if (!items.length) return "";
      const tags = items.map((t) => `<span class="cv-tag">${esc(t)}</span>`).join("");
      return `<section class="cv-block"><h2>${iconHtml}${label}</h2><div class="cv-tags">${tags}</div></section>`;
    }
    const items = sections[key] || [];
    if (!items.length) return "";
    const lis = items.map((it) => `<li>${esc(it)}</li>`).join("");
    return `<section class="cv-block"><h2>${iconHtml}${label}</h2><ul class="cv-list">${lis}</ul></section>`;
  };

  const photoHtml =
    d.show_photo && d.photo_data_url
      ? `<div class="cv-photo-wrap"><img class="cv-photo cv-photo-${esc(d.photo_shape || "circle")}" src="${esc(d.photo_data_url)}" alt="${esc(sections.display_name)}" /></div>`
      : "";

  const contactSvg = state.cvIconSvgs[icons.contact || "mail"] || "";
  const contactHtml = sections.contact.length
    ? `<section class="cv-block"><h2>${contactSvg ? `<span class="cv-icon">${contactSvg}</span>` : ""}${esc(labels.contact)}</h2><ul class="cv-contact-list">${sections.contact.map((c) => `<li>${esc(c)}</li>`).join("")}</ul></section>`
    : "";

  const order = d.section_order || [];
  const sidebarSet = new Set(d.sidebar_sections || []);
  let bodyHtml = "";
  if (d.layout === "two_column") {
    const side = contactHtml ? [contactHtml] : [];
    const main = [];
    for (const key of order) {
      const htmlBlock = renderBlock(key);
      if (!htmlBlock) continue;
      if (sidebarSet.has(key)) side.push(htmlBlock);
      else main.push(htmlBlock);
    }
    bodyHtml = `<div class="cv-columns"><aside class="cv-sidebar">${side.join("")}</aside><div class="cv-main">${main.join("")}</div></div>`;
  } else {
    const single = contactHtml ? [contactHtml] : [];
    for (const key of order) {
      const htmlBlock = renderBlock(key);
      if (htmlBlock) single.push(htmlBlock);
    }
    bodyHtml = `<div class="cv-single">${single.join("")}</div>`;
  }

  host.innerHTML = `
    <article class="cv-sheet cv-layout-${esc(d.layout || "two_column")} cv-accent-${esc(d.accent_theme || "navy")} cv-font-${esc(d.font_family || "sans")} cv-density-${esc(d.density || "comfortable")}">
      <header class="cv-header">
        ${photoHtml}
        <div class="cv-identity">
          <h1>${esc(sections.display_name || "Candidate")}</h1>
          ${sections.headline ? `<p class="cv-headline">${esc(sections.headline)}</p>` : ""}
        </div>
      </header>
      ${bodyHtml}
    </article>
  `;
}

function stopCvWebcam() {
  if (state.webcamStream) {
    state.webcamStream.getTracks().forEach((t) => t.stop());
    state.webcamStream = null;
  }
  const video = document.getElementById("cvWebcamVideo");
  const capBtn = document.getElementById("cvWebcamCaptureBtn");
  const stopBtn = document.getElementById("cvWebcamStopBtn");
  if (video) {
    video.srcObject = null;
    video.hidden = true;
  }
  if (capBtn) capBtn.hidden = true;
  if (stopBtn) stopBtn.hidden = true;
}

async function loadCvStudio() {
  if (!document.getElementById("cvStudioPanel")) return;
  try {
    const meta = await api("/api/cv-studio/design");
    state.cvDesign = meta.design;
    state.cvIconSvgs = meta.icon_svgs || {};
    state.cvIcons = meta.icons || [];
    const layoutEl = document.getElementById("cvDesignLayout");
    const accentEl = document.getElementById("cvDesignAccent");
    const fontEl = document.getElementById("cvDesignFont");
    const densityEl = document.getElementById("cvDesignDensity");
    const langEl = document.getElementById("cvDesignLang");
    const shapeEl = document.getElementById("cvPhotoShape");
    const showEl = document.getElementById("cvShowPhoto");
    if (layoutEl) layoutEl.value = meta.design.layout || "two_column";
    if (accentEl) accentEl.value = meta.design.accent_theme || "navy";
    if (fontEl) fontEl.value = meta.design.font_family || "sans";
    if (densityEl) densityEl.value = meta.design.density || "comfortable";
    if (langEl) langEl.value = meta.design.language || "auto";
    if (shapeEl) shapeEl.value = meta.design.photo_shape || "circle";
    if (showEl) showEl.checked = Boolean(meta.design.show_photo);
    renderCvStudioSectionControls();
    renderCvStudioPreview();
  } catch {
    // ignore
  }
}

async function loadCvRevisions() {
  const container = document.getElementById("cvRevisionsList");
  if (!container) return;
  try {
    const revs = await api("/api/cv/revisions");
    container.replaceChildren();
    if (!revs.length) {
      const p = document.createElement("p");
      p.className = "muted";
      p.textContent = "No tailored CV revisions yet. Open any job in Discover and click Prepare tailored CV & letter.";
      container.appendChild(p);
      return;
    }
    for (const rev of revs) {
      const card = document.createElement("div");
      card.className = "job-card glass-surface";
      const head = document.createElement("div");
      head.className = "job-header";
      const info = document.createElement("div");
      const h3 = document.createElement("h3");
      h3.className = "job-title";
      h3.textContent = rev.title || `Revision #${rev.id}`;
      const meta = document.createElement("div");
      meta.className = "job-meta";
      const atsScore = rev.ats_audit?.ats_score;
      const pill = document.createElement("span");
      pill.className = atsScore !== undefined && atsScore >= 70 ? "pill pill-ok" : "pill";
      pill.textContent = atsScore !== undefined ? `ATS ${Math.round(atsScore)}%` : "Grounded CV";
      const stamp = document.createElement("span");
      stamp.textContent = (rev.updated_at || "").replace("T", " ").slice(0, 16);
      meta.append(pill, stamp);
      info.append(h3, meta);

      const actions = document.createElement("div");
      actions.className = "job-actions";
      const dlVis = document.createElement("a");
      dlVis.className = "btn-secondary";
      dlVis.href = `/api/cv/revisions/${encodeURIComponent(rev.id)}/export.visual.html`;
      dlVis.target = "_blank";
      dlVis.rel = "noopener noreferrer";
      dlVis.textContent = "Visual A4";
      const dlPdf = document.createElement("a");
      dlPdf.className = "btn-secondary";
      dlPdf.href = `/api/cv/revisions/${encodeURIComponent(rev.id)}/export.pdf`;
      dlPdf.setAttribute("download", `yascareer-cv-revision-${rev.id}.pdf`);
      dlPdf.textContent = "PDF";
      const dlDocx = document.createElement("a");
      dlDocx.className = "btn-secondary";
      dlDocx.href = `/api/cv/revisions/${encodeURIComponent(rev.id)}/export.docx`;
      dlDocx.setAttribute("download", `yascareer-cv-revision-${rev.id}.docx`);
      dlDocx.textContent = "DOCX";
      const dlMd = document.createElement("a");
      dlMd.className = "btn-ghost";
      dlMd.href = `/api/cv/revisions/${encodeURIComponent(rev.id)}/export.md`;
      dlMd.setAttribute("download", `yascareer-cv-revision-${rev.id}.md`);
      dlMd.textContent = "Markdown";
      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "btn-ghost";
      delBtn.textContent = "Delete";
      delBtn.addEventListener("click", async () => {
        await api(`/api/cv/revisions/${encodeURIComponent(rev.id)}`, { method: "DELETE" });
        await loadCvRevisions();
      });
      actions.append(dlVis, dlPdf, dlDocx, dlMd, delBtn);
      head.append(info, actions);
      card.appendChild(head);
      container.appendChild(card);
    }
  } catch (err) {
    setStatus("cvRevisionsStatus", `Could not load revisions: ${err.message}`, true);
  }
}

async function loadAutopilot() {
  if (!document.getElementById("autopilotPanel")) return;
  try {
    const cfg = await api("/api/autopilot/config");
    document.getElementById("apEnabled").checked = Boolean(cfg.enabled);
    document.getElementById("apInterval").value = cfg.interval_hours ?? 6;
    document.getElementById("apAutoApply").checked = Boolean(cfg.run_auto_apply);
    document.getElementById("apEmlDir").value = cfg.eml_watch_dir || "";
    if (cfg.last_run_at) {
      setStatus("autopilotStatus", `Last run: ${cfg.last_run_at.replace("T", " ").slice(0, 16)}`);
    }
  } catch {
    // ignore
  }
}

async function loadBlockedCompanies() {
  const list = document.getElementById("blockedCompaniesList");
  if (!list) return;
  try {
    const rows = await api("/api/blocked-companies");
    list.replaceChildren();
    if (!rows.length) {
      const p = document.createElement("p");
      p.className = "muted";
      p.textContent = "No blocked companies.";
      list.appendChild(p);
      return;
    }
    for (const row of rows) {
      const card = document.createElement("div");
      card.className = "sub-card";
      const head = document.createElement("div");
      head.className = "job-header";
      const name = document.createElement("strong");
      name.textContent = `${row.company_norm} (${row.dismissals} dismissed)`;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn-ghost";
      btn.textContent = "Unblock";
      btn.addEventListener("click", async () => {
        await api(`/api/blocked-companies/${encodeURIComponent(row.company_norm)}`, { method: "DELETE" });
        await loadBlockedCompanies();
      });
      head.append(name, btn);
      card.appendChild(head);
      list.appendChild(card);
    }
  } catch {
    // ignore
  }
}

async function loadNotifications() {
  const badge = document.getElementById("notifBadge");
  const list = document.getElementById("notificationsList");
  try {
    const data = await api("/api/notifications?limit=30");
    const unread = Number(data.unread_count || 0);
    if (badge) {
      badge.hidden = unread === 0;
      badge.textContent = String(unread);
    }
    const items = data.items || [];
    if (items.length && items[0].id > state.lastNotifiedId && !items[0].read) {
      if (state.lastNotifiedId > 0 && "Notification" in window && Notification.permission === "granted") {
        new Notification(items[0].title, { body: items[0].body || "" });
      }
      state.lastNotifiedId = items[0].id;
    }
    if (!list) return;
    list.replaceChildren();
    if (!items.length) {
      const p = document.createElement("p");
      p.className = "muted";
      p.textContent = "No notifications yet.";
      list.appendChild(p);
      return;
    }
    for (const n of items) {
      const card = document.createElement("div");
      card.className = "sub-card";
      const head = document.createElement("div");
      head.className = "job-header";
      const title = document.createElement("strong");
      title.textContent = n.title;
      const right = document.createElement("div");
      right.className = "job-actions";
      const pill = document.createElement("span");
      pill.className = n.read ? "pill" : "pill pill-accent";
      pill.textContent = n.read ? "Read" : "New";
      right.appendChild(pill);
      if (!n.read) {
        const readBtn = document.createElement("button");
        readBtn.type = "button";
        readBtn.className = "btn-ghost";
        readBtn.textContent = "Mark read";
        readBtn.addEventListener("click", async () => {
          await api(`/api/notifications/${encodeURIComponent(n.id)}/read`, { method: "POST" });
          await loadNotifications();
        });
        right.appendChild(readBtn);
      }
      head.append(title, right);
      const body = document.createElement("div");
      body.className = "muted";
      body.textContent = `${n.body} · ${(n.created_at || "").replace("T", " ").slice(0, 16)}`;
      card.append(head, body);
      list.appendChild(card);
    }
  } catch {
    // ignore
  }
}

async function renderAutoApplyRunItems(runId, container) {
  container.replaceChildren();
  const loading = document.createElement("p");
  loading.className = "muted";
  loading.textContent = "Loading run details...";
  container.appendChild(loading);
  try {
    const detail = await api(`/api/auto-apply/runs/${encodeURIComponent(runId)}`);
    container.replaceChildren();
    if (!detail.items || !detail.items.length) {
      const empty = document.createElement("p");
      empty.className = "muted";
      empty.textContent = "No jobs evaluated in this run.";
      container.appendChild(empty);
      return;
    }
    for (const item of detail.items) {
      const sub = document.createElement("div");
      sub.className = "sub-card";
      const top = document.createElement("div");
      top.className = "job-header";
      const title = document.createElement("strong");
      title.textContent = `${item.job_title} — ${item.job_company}`;
      const badge = document.createElement("span");
      const statusTier = item.status === "confirmed_sent" ? "ok" : item.status === "prepared" ? "accent" : "warn";
      badge.className = `pill pill-${statusTier}`;
      badge.textContent = item.status;
      top.append(title, badge);

      const meta = document.createElement("div");
      meta.className = "job-meta";
      meta.textContent = `Match ${item.match_score ?? "-"}% · Skills ${item.skill_match_percent ?? "-"}% · ${item.reason || ""}`;

      sub.append(top, meta);
      if (item.application_id || item.apply_url) {
        const links = document.createElement("div");
        links.className = "job-actions";
        if (item.application_id) {
          const vis = document.createElement("a");
          vis.className = "btn-secondary";
          vis.href = `/api/applications/${encodeURIComponent(item.application_id)}/export.visual.html`;
          vis.target = "_blank";
          vis.rel = "noopener noreferrer";
          vis.textContent = "Visual CV (A4)";
          const visLet = document.createElement("a");
          visLet.className = "btn-secondary";
          visLet.href = `/api/applications/${encodeURIComponent(item.application_id)}/cover-letter.visual.html`;
          visLet.target = "_blank";
          visLet.rel = "noopener noreferrer";
          visLet.textContent = "Visual Letter (A4)";
          const pdf = document.createElement("a");
          pdf.className = "btn-secondary";
          pdf.href = `/api/applications/${encodeURIComponent(item.application_id)}/export.pdf`;
          pdf.setAttribute("download", `yascareer-application-${item.application_id}-cv.pdf`);
          pdf.textContent = "CV (PDF)";
          const docx = document.createElement("a");
          docx.className = "btn-secondary";
          docx.href = `/api/applications/${encodeURIComponent(item.application_id)}/export.docx`;
          docx.setAttribute("download", `yascareer-application-${item.application_id}-cv.docx`);
          docx.textContent = "CV (DOCX)";
          links.append(vis, visLet, pdf, docx);
        }
        if (item.apply_url && /^https?:\/\//i.test(item.apply_url)) {
          const open = document.createElement("a");
          open.className = "btn-ghost";
          open.href = item.apply_url;
          open.target = "_blank";
          open.rel = "noopener noreferrer";
          open.textContent = "Open job";
          links.appendChild(open);
        }
        sub.appendChild(links);
      }
      container.appendChild(sub);
    }
  } catch (err) {
    container.textContent = `Could not load run items: ${err.message}`;
  }
}

async function loadAutoApply() {
  if (!document.getElementById("autoApplyPanel")) return;
  try {
    const cfg = await api("/api/auto-apply/config");
    document.getElementById("aaMinScore").value = cfg.min_match_score ?? 70;
    document.getElementById("aaMinSkills").value = cfg.min_skill_match_percent ?? 60;
    document.getElementById("aaMaxPerRun").value = cfg.max_applications_per_run ?? 10;
    document.getElementById("aaReqWorkModel").checked = Boolean(cfg.require_work_model_match);
    document.getElementById("aaReqLang").checked = Boolean(cfg.require_language_match);
    document.getElementById("aaReqLoc").checked = Boolean(cfg.require_location_match);
    document.getElementById("aaExclude").value = (cfg.exclude_keywords || []).join(", ");

    const runs = await api("/api/auto-apply/runs");
    const box = document.getElementById("autoApplyRunsList");
    box.replaceChildren();
    for (const run of runs.slice(0, 5)) {
      const card = document.createElement("div");
      card.className = "job-card glass-surface";
      const head = document.createElement("div");
      head.className = "job-header";
      const info = document.createElement("div");
      const h3 = document.createElement("h3");
      h3.className = "job-title";
      h3.textContent = `Auto-Apply Run #${run.id}`;
      const statusPill = document.createElement("span");
      statusPill.className = run.status === "confirmed" ? "pill pill-ok" : "pill pill-accent";
      statusPill.textContent = run.status;
      const meta = document.createElement("div");
      meta.className = "job-meta";
      meta.textContent = `Prepared: ${run.prepared_count} · Confirmed: ${run.confirmed_count} · Skipped: ${run.skipped_count} · ${(run.created_at || "").replace("T", " ").slice(0, 16)}`;
      info.append(h3, meta);
      head.append(info, statusPill);
      card.appendChild(head);

      if (run.prepared_count > run.confirmed_count) {
        const confirmRow = document.createElement("div");
        confirmRow.className = "job-actions";
        const phraseInput = document.createElement("input");
        phraseInput.type = "text";
        phraseInput.placeholder = "Type CONFIRM SEND";
        phraseInput.setAttribute("aria-label", "Batch confirmation phrase");
        const confirmBtn = document.createElement("button");
        confirmBtn.type = "button";
        confirmBtn.className = "btn-primary";
        confirmBtn.textContent = "Confirm batch & mark sent";
        confirmBtn.addEventListener("click", async () => {
          try {
            const res = await api(`/api/auto-apply/runs/${run.id}/confirm`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                confirmed_by_user: true,
                confirmation_phrase: phraseInput.value.trim(),
              }),
            });
            setStatus(
              "autoApplyStatus",
              `Run #${run.id}: confirmed ${res.receipts.length} application(s).`
            );
            await Promise.all([loadAutoApply(), loadApplications(), loadAnalytics(), refreshStats(), loadNotifications()]);
          } catch (err) {
            setStatus("autoApplyStatus", `Confirmation failed: ${err.message}`, true);
          }
        });
        confirmRow.append(phraseInput, confirmBtn);
        card.appendChild(confirmRow);
      }

      const details = document.createElement("details");
      details.className = "history";
      const summary = document.createElement("summary");
      summary.textContent = `Inspect evaluated jobs (${run.prepared_count} prepared, ${run.skipped_count} skipped)`;
      const itemsBox = document.createElement("div");
      itemsBox.className = "cards-stack";
      details.append(summary, itemsBox);
      details.addEventListener("toggle", () => {
        if (details.open && !itemsBox.dataset.loaded) {
          itemsBox.dataset.loaded = "1";
          renderAutoApplyRunItems(run.id, itemsBox);
        }
      });
      card.appendChild(details);
      box.appendChild(card);
    }
  } catch (err) {
    setStatus("autoApplyStatus", `Auto-Apply load error: ${err.message}`, true);
  }
}

async function loadPresetPacks() {
  const { packs } = await api("/api/sources/presets");
  const container = document.getElementById("presetPacksList");
  container.replaceChildren();
  const toggle = async (body) => {
    try {
      await api("/api/sources/presets/toggle", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      setStatus("presetsStatus", body.enabled ? "Enabled." : "Disabled.");
      await Promise.all([loadPresetPacks(), loadSources(), refreshStats()]);
    } catch (err) {
      setStatus("presetsStatus", `Could not update: ${err.message}`, true);
    }
  };
  for (const pack of packs) {
    const box = document.createElement("div");
    box.className = "job-card glass-surface";
    const head = document.createElement("div");
    head.className = "job-header";
    const title = document.createElement("div");
    const h3 = document.createElement("h3");
    h3.className = "job-title";
    h3.textContent = pack.label;
    const desc = document.createElement("div");
    desc.className = "status-line";
    desc.textContent = pack.description;
    title.append(h3, desc);
    const actions = document.createElement("div");
    actions.className = "job-actions";
    const allOn = pack.presets.every((p) => p.enabled);
    const packBtn = document.createElement("button");
    packBtn.type = "button";
    packBtn.className = "btn-primary";
    packBtn.textContent = allOn ? "Turn pack off" : "Turn pack on";
    packBtn.addEventListener("click", () => toggle({ pack: pack.key, enabled: !allOn }));
    actions.append(packBtn);
    head.append(title, actions);
    box.append(head);
    for (const p of pack.presets) {
      const line = document.createElement("label");
      line.className = "field pack-preset-line";
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = p.enabled;
      cb.addEventListener("change", () => toggle({ key: p.key, enabled: cb.checked }));
      const text = document.createElement("span");
      text.textContent = `${p.name}: ${p.description}`;
      line.append(cb, text);
      box.append(line);
    }
    container.append(box);
  }
}

async function loadSources() {
  const sources = await api("/api/sources");
  state.sources = sources;
  const container = document.getElementById("sourcesList");
  container.innerHTML = "";
  if (!sources.length) {
    container.innerHTML = '<p class="muted">No sources configured yet.</p>';
    return;
  }
  for (const s of sources) {
    const row = document.createElement("div");
    row.className = "job-card glass-surface";
    row.innerHTML = `
      <div class="job-header">
        <div>
          <h3 class="job-title"></h3>
          <div class="job-meta">
            <span></span>
            <span class="pill"></span>
            <span class="pill">${s.enabled ? "Enabled" : "Disabled"}</span>
          </div>
          <div class="status-line"></div>
        </div>
        <div class="job-actions">
          <button class="btn-ghost" data-s="validate" type="button">Validate</button>
          <button class="btn-ghost" data-s="toggle" type="button">${s.enabled ? "Disable" : "Enable"}</button>
          <button class="btn-primary" data-s="sync" type="button">Sync now</button>
        </div>
      </div>
    `;
    row.querySelector(".job-title").textContent = s.name;
    const meta = row.querySelectorAll(".job-meta > span");
    meta[0].textContent = `Adapter: ${s.adapter_type} · Rate limit: ${s.rate_limit_seconds}s`;
    meta[1].textContent = `Status: ${s.last_status}`;
    const errLine = row.querySelector(".status-line");
    if (s.last_error) {
      errLine.textContent = `Last error: ${s.last_error}`;
      errLine.classList.add("text-err");
    } else if (s.last_run_at) {
      errLine.textContent = `Last checked: ${s.last_run_at}`;
    }

    row.querySelector('[data-s="validate"]').addEventListener("click", async () => {
      setStatus("sourcesStatus", `Validating ${s.name}...`);
      try {
        const res = await api(`/api/sources/${s.id}/validate`, { method: "POST" });
        setStatus("sourcesStatus", `${s.name}: ${res.message}`, !res.ok);
        await loadSources();
      } catch (err) {
        setStatus("sourcesStatus", `Validation error: ${err.message}`, true);
      }
    });

    row.querySelector('[data-s="toggle"]').addEventListener("click", async () => {
      await api(`/api/sources/${s.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled: !s.enabled }),
      });
      await Promise.all([loadSources(), refreshStats()]);
    });

    row.querySelector('[data-s="sync"]').addEventListener("click", async () => {
      const limit = state.settings?.default_sync_limit || 25;
      setStatus("sourcesStatus", `Syncing ${s.name}...`);
      try {
        const res = await api(`/api/sources/${s.id}/sync?limit=${limit}`, { method: "POST" });
        setStatus(
          "sourcesStatus",
          `Synced ${res.fetched} jobs (${res.inserted} new, ${res.duplicates} duplicates)`
        );
        await Promise.all([loadSources(), loadJobs(), refreshStats(), loadDigest()]);
      } catch (err) {
        setStatus("sourcesStatus", `Sync failed: ${err.message}`, true);
        await loadSources();
      }
    });
    container.appendChild(row);
  }
}

async function loadQueue() {
  const items = await api("/api/queue");
  const container = document.getElementById("queueList");
  if (!container) return;
  container.innerHTML = "";
  if (!items.length) {
    container.innerHTML = '<p class="muted">No background queue items yet.</p>';
    return;
  }
  for (const item of items) {
    const row = document.createElement("div");
    row.className = "job-card glass-surface";
    const canPause = item.status === "pending" || item.status === "running";
    const canResume = item.status === "paused";
    const canCancel = item.status === "pending" || item.status === "running" || item.status === "paused";

    row.innerHTML = `
      <div class="job-header">
        <div>
          <h3 class="job-title">${esc(item.job_type)} #${esc(item.id)}</h3>
          <div class="job-meta">
            <span class="pill">Status: ${esc(item.status)}</span>
            <span>Attempts: ${esc(item.attempts)}/${esc(item.max_attempts)}</span>
            <span>Progress: ${esc(item.progress_current)}/${esc(item.progress_total)}</span>
          </div>
        </div>
        <div class="job-actions">
          ${canPause ? '<button class="btn-ghost" data-q="pause" type="button">Pause</button>' : ""}
          ${canResume ? '<button class="btn-ghost" data-q="resume" type="button">Resume</button>' : ""}
          ${canCancel ? '<button class="btn-ghost" data-q="cancel" type="button">Cancel</button>' : ""}
        </div>
      </div>
    `;
    const pauseBtn = row.querySelector('[data-q="pause"]');
    if (pauseBtn) {
      pauseBtn.addEventListener("click", async () => {
        await api(`/api/queue/${item.id}/pause`, { method: "POST" });
        await loadQueue();
      });
    }
    const resumeBtn = row.querySelector('[data-q="resume"]');
    if (resumeBtn) {
      resumeBtn.addEventListener("click", async () => {
        await api(`/api/queue/${item.id}/resume`, { method: "POST" });
        await loadQueue();
      });
    }
    const cancelBtn = row.querySelector('[data-q="cancel"]');
    if (cancelBtn) {
      cancelBtn.addEventListener("click", async () => {
        await api(`/api/queue/${item.id}/cancel`, { method: "POST" });
        await loadQueue();
      });
    }
    container.appendChild(row);
  }
}

async function loadInterviews() {
  const container = document.getElementById("interviewsList");
  if (!container) return;
  const rows = await api("/api/interviews");
  container.innerHTML = "";
  if (!rows.length) {
    container.innerHTML = '<p class="muted">No interviews scheduled yet.</p>';
    return;
  }
  for (const iv of rows) {
    const card = document.createElement("div");
    card.className = "job-card glass-surface";
    card.innerHTML = `
      <div class="job-header">
        <div>
          <h3 class="job-title"></h3>
          <div class="job-meta">
            <span class="pill">${esc(iv.interview_type)}</span>
            <span class="pill">${esc(iv.status)}</span>
            <span></span>
          </div>
        </div>
        <div class="job-actions">
          ${iv.status === "scheduled" ? '<button class="btn-ghost" data-iv="completed" type="button">Mark completed</button><button class="btn-ghost" data-iv="cancelled" type="button">Cancel</button>' : ""}
        </div>
      </div>
    `;
    card.querySelector(".job-title").textContent = `App #${iv.application_id} — ${iv.scheduled_for}`;
    card.querySelectorAll(".job-meta > span")[2].textContent = iv.location_or_link || iv.notes || "";
    card.querySelectorAll("[data-iv]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await api(`/api/interviews/${iv.id}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ status: btn.dataset.iv }),
        });
        await loadInterviews();
      });
    });
    container.appendChild(card);
  }
}

async function loadApplications() {
  const apps = await api("/api/applications");
  const container = document.getElementById("applicationsList");
  const ivSelect = document.getElementById("ivAppSelect");
  const emSelect = document.getElementById("emAppSelect");

  if (ivSelect) {
    ivSelect.innerHTML = "";
    for (const a of apps) {
      const opt = document.createElement("option");
      opt.value = a.id;
      opt.textContent = `#${a.id} ${a.job_title} (${a.job_company})`;
      ivSelect.appendChild(opt);
    }
  }
  if (emSelect) {
    emSelect.innerHTML = '<option value="">None (general log)</option>';
    for (const a of apps) {
      const opt = document.createElement("option");
      opt.value = a.id;
      opt.textContent = `#${a.id} ${a.job_title} (${a.job_company})`;
      emSelect.appendChild(opt);
    }
  }

  if (!container) return;
  container.innerHTML = "";
  if (!apps.length) {
    container.innerHTML =
      '<p class="muted">No drafts yet. Open Discover and click Prepare tailored CV & letter, or run Auto-Apply Mode above.</p>';
    return;
  }

  for (const app of apps) {
    const card = document.createElement("article");
    card.className = "job-card glass-surface";
    const stageOptions = [
      "draft",
      "ready_for_review",
      "interviewing",
      "offer",
      "rejected",
      "withdrawn",
    ];
    if (app.confirmed_by_user) {
      stageOptions.push("confirmed_sent");
    }

    card.innerHTML = `
      <div class="job-header">
        <div>
          <h3 class="job-title"></h3>
          <div class="job-meta">
            <span class="pill">Stage: ${esc(app.stage)}</span>
            <span class="pill">${app.confirmation_receipt ? "Receipt: " + esc(app.confirmation_receipt) : "Unconfirmed draft"}</span>
          </div>
        </div>
        <div class="job-actions">
          <button class="btn-secondary" data-action="interview-prep" type="button">Prepare for interview</button>
          <a class="btn-secondary" href="/api/applications/${encodeURIComponent(app.id)}/export.visual.html" target="_blank" rel="noopener noreferrer">Visual CV (A4)</a>
          <a class="btn-secondary" href="/api/applications/${encodeURIComponent(app.id)}/cover-letter.visual.html" target="_blank" rel="noopener noreferrer">Visual Letter (A4)</a>
          <a class="btn-secondary" href="/api/applications/${encodeURIComponent(app.id)}/export.pdf" download="yascareer-application-${encodeURIComponent(app.id)}-cv.pdf">CV (PDF)</a>
          <a class="btn-secondary" href="/api/applications/${encodeURIComponent(app.id)}/export.docx" download="yascareer-application-${encodeURIComponent(app.id)}-cv.docx">CV (DOCX)</a>
          <a class="btn-ghost" href="/api/applications/${encodeURIComponent(app.id)}/export" target="_blank">Export Markdown</a>
        </div>
      </div>
      <label class="field">
        <span>Cover letter</span>
        <textarea rows="8" data-field="cover_letter_draft"></textarea>
      </label>
      <label class="field">
        <span>CV for this job</span>
        <textarea rows="8" data-field="cv_draft"></textarea>
      </label>
      <div class="job-actions">
        <button class="btn-primary" data-action="save-text" type="button">Save text</button>
        <button class="btn-secondary" data-action="ai-cover" type="button">Improve letter with AI</button>
        <button class="btn-secondary" data-action="ai-cv" type="button">Improve CV with AI</button>
      </div>
      <div class="row-fields">
        <label class="field">
          <span>Stage</span>
          <select data-field="stage">
            ${stageOptions.map((st) => `<option value="${st}" ${app.stage === st ? "selected" : ""}>${st}</option>`).join("")}
          </select>
        </label>
        <label class="field">
          <span>Follow-up date</span>
          <input data-field="follow_up_date" type="date" />
        </label>
      </div>
      <label class="field">
        <span>Response / rejection notes</span>
        <input data-field="response_notes" type="text" placeholder="Recruiter feedback, rejection reason, or next step" />
      </label>
      <div class="job-actions">
        <button class="btn-secondary" data-action="save-tracking" type="button">Save tracking</button>
        ${app.confirmed_by_user ? "" : '<input data-field="phrase" type="text" placeholder="Type CONFIRM SEND" aria-label="Confirmation phrase" /><button class="btn-primary" data-action="confirm" type="button">Confirm &amp; mark sent</button>'}
      </div>
      <details class="history">
        <summary>History</summary>
        <ol class="history-list"></ol>
      </details>
      <div class="status-line" aria-live="polite"></div>
    `;
    const histDetails = card.querySelector("details.history");
    histDetails.addEventListener("toggle", () => {
      if (histDetails.open) loadHistory(app.id, histDetails.querySelector("ol"));
    });
    card.querySelector(".job-title").textContent = `${app.job_title} — ${app.job_company}`;
    card.querySelector('[data-field="cover_letter_draft"]').value = app.cover_letter_draft || "";
    card.querySelector('[data-field="cv_draft"]').value = app.cv_draft || "";
    card.querySelector('[data-field="follow_up_date"]').value = app.follow_up_date || "";
    card.querySelector('[data-field="response_notes"]').value = app.response_notes || "";

    card.querySelector('[data-action="interview-prep"]').addEventListener("click", () => {
      openInterviewPrepDialog(app.job_id, app.id);
    });

    const statusEl = card.querySelector(".status-line");

    card.querySelector('[data-action="save-tracking"]').addEventListener("click", async () => {
      try {
        await api(`/api/applications/${app.id}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            stage: card.querySelector('[data-field="stage"]').value,
            follow_up_date: card.querySelector('[data-field="follow_up_date"]').value || null,
            response_notes: card.querySelector('[data-field="response_notes"]').value.trim(),
          }),
        });
        statusEl.textContent = "Tracking saved.";
        statusEl.classList.remove("text-err");
        await Promise.all([loadApplications(), loadAnalytics()]);
      } catch (err) {
        statusEl.textContent = err.message;
        statusEl.classList.add("text-err");
      }
    });

    const say = (text, failed = false) => {
      statusEl.textContent = text;
      statusEl.classList.toggle("text-err", failed);
    };
    card.querySelector('[data-action="save-text"]').addEventListener("click", async () => {
      try {
        await api(`/api/applications/${app.id}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            cover_letter_draft: card.querySelector('[data-field="cover_letter_draft"]').value,
            cv_draft: card.querySelector('[data-field="cv_draft"]').value,
          }),
        });
        say("Saved");
      } catch (err) {
        say(err.message, true);
      }
    });
    for (const [action, kind, field] of [["ai-cover", "cover", "cover_letter_draft"], ["ai-cv", "cv", "cv_draft"]]) {
      const button = card.querySelector(`[data-action="${action}"]`);
      button.addEventListener("click", async () => {
        button.disabled = true;
        say("Writing… this can take a minute");
        try {
          const res = await api(`/api/applications/${app.id}/ai-draft`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ kind }),
          });
          card.querySelector(`[data-field="${field}"]`).value = res.text;
          const ungrounded = res.grounding?.ungrounded_keywords || [];
          if (ungrounded.length) {
            say(`Warning: AI added unverified skills (${ungrounded.join(", ")}). Review before saving!`, true);
          } else {
            say("Grounding check passed. Review and press Save text.");
          }
        } catch (err) {
          say(err.message, true);
        }
        button.disabled = false;
      });
    }

    const confirmBtn = card.querySelector('[data-action="confirm"]');
    if (confirmBtn) {
      confirmBtn.addEventListener("click", async () => {
        const phrase = card.querySelector('[data-field="phrase"]').value.trim();
        try {
          await api(`/api/applications/${app.id}/submit`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ confirmed_by_user: true, confirmation_phrase: phrase }),
          });
          await Promise.all([loadApplications(), loadAnalytics(), refreshStats()]);
        } catch (err) {
          statusEl.textContent = err.message;
          statusEl.classList.add("text-err");
        }
      });
    }
    container.appendChild(card);
  }
}

function switchView(view) {
  if (state.view === "profile" && view !== "profile") stopCvWebcam();
  state.view = view;
  document.querySelectorAll(".nav-item").forEach((b) => {
    const isActive = b.dataset.view === view;
    b.classList.toggle("active", isActive);
    if (isActive) {
      b.setAttribute("aria-current", "page");
    } else {
      b.removeAttribute("aria-current");
    }
  });
  document.querySelectorAll(".view-panel").forEach((p) => {
    p.classList.toggle("active", p.id === `view-${view}`);
  });
  const titles = {
    discover: "Discover",
    profile: "Profile & CV",
    sources: "Sources & Queue",
    applications: "Applications",
    reminders: "Reminders & Alerts",
    settings: "Settings & Backup",
  };
  if (view === "reminders") {
    loadReminders();
    loadNotifications();
  }
  if (view === "profile") {
    loadCvRevisions();
    loadCvStudio();
  }
  if (view === "applications") {
    loadAnalytics();
    loadAutoApply();
  }
  if (view === "sources") loadAutopilot();
  if (view === "settings") loadBlockedCompanies();
  document.getElementById("pageTitle").textContent = titles[view] || "YasCareer";
}


async function loadHistory(appId, list) {
  list.textContent = "";
  try {
    const events = await api(`/api/history?application_id=${encodeURIComponent(appId)}`);
    if (!events.length) {
      const li = document.createElement("li");
      li.textContent = "No history yet.";
      list.appendChild(li);
    }
    for (const ev of events) {
      const li = document.createElement("li");
      li.textContent = `${ev.created_at.replace("T", " ").slice(0, 16)} · ${ev.message}`;
      list.appendChild(li);
    }
  } catch (err) {
    list.textContent = `History unavailable: ${err.message}`;
  }
}

async function loadReminders() {
  const list = document.getElementById("remindersList");
  if (!list) return;
  list.textContent = "";
  try {
    const items = await api("/api/reminders");
    setStatus("remindersStatus", items.length ? "" : "Nothing due in the next 14 days.");
    for (const it of items) {
      const card = document.createElement("div");
      card.className = "job-card glass-surface";
      const title = document.createElement("h3");
      title.className = "job-title";
      title.textContent = it.title;
      const meta = document.createElement("div");
      meta.className = "job-meta";
      const pill = document.createElement("span");
      pill.className = `pill reminder-${it.status}`;
      pill.textContent = it.status === "overdue" ? "Overdue" : it.status === "today" ? "Today" : "Upcoming";
      const due = document.createElement("span");
      due.textContent = it.due.replace("T", " ").slice(0, 16);
      meta.append(pill, due);
      card.append(title, meta);
      list.appendChild(card);
    }
    maybeNotify(items);
  } catch (err) {
    setStatus("remindersStatus", `Reminders unavailable: ${err.message}`, true);
  }
}

function maybeNotify(items) {
  if (!("Notification" in window) || Notification.permission !== "granted") return;
  const urgent = items.filter((i) => i.status !== "upcoming");
  const today = new Date().toISOString().slice(0, 10);
  if (!urgent.length || localStorage.getItem("yc-notified") === today) return;
  localStorage.setItem("yc-notified", today);
  new Notification("YasCareer reminders", { body: `${urgent.length} item(s) due or overdue.` });
}

function initNotifyButton() {
  const btn = document.getElementById("notifyBtn");
  if (!btn) return;
  if (!("Notification" in window)) {
    btn.disabled = true;
    btn.textContent = "Notifications not supported in this browser";
    return;
  }
  btn.addEventListener("click", async () => {
    const result = await Notification.requestPermission();
    btn.textContent =
      result === "granted" ? "Desktop notifications enabled" : "Notifications blocked by browser";
    if (result === "granted") {
      loadReminders();
      loadNotifications();
    }
  });
}

document.addEventListener("DOMContentLoaded", async () => {
  updateOfflineBanner();
  initNotifyButton();
  initPwa();
  window.addEventListener("online", updateOfflineBanner);
  window.addEventListener("offline", updateOfflineBanner);

  const dialog = document.getElementById("detailDialog");
  const dialogClose = document.getElementById("dialogCloseBtn");
  if (dialog && dialogClose) {
    dialogClose.addEventListener("click", () => {
      if (typeof dialog.close === "function") dialog.close();
      else dialog.removeAttribute("open");
    });
  }
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && dialog?.hasAttribute("open")) {
      if (typeof dialog.close === "function") dialog.close();
      else dialog.removeAttribute("open");
    }
  });

  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });

  document.getElementById("themeToggle").addEventListener("click", async () => {
    const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    applyThemeAndDir(next, document.documentElement.getAttribute("dir") || "ltr");
    await persistSettings({ theme: next }).catch(() => {});
  });

  document.getElementById("onboardProfileBtn").addEventListener("click", () => {
    switchView("profile");
  });

  document.getElementById("onboardDemoBtn").addEventListener("click", async () => {
    setStatus("onboardingStatus", "Loading synthetic demo...");
    try {
      const res = await api("/api/demo/load", { method: "POST" });
      setStatus("onboardingStatus", `Loaded ${res.inserted} synthetic demo jobs.`);
      await Promise.all([loadProfile(), loadJobs(), loadAnalytics(), refreshStats(), loadDigest()]);
    } catch (err) {
      setStatus("onboardingStatus", `Demo load failed: ${err.message}`, true);
    }
  });

  document.getElementById("onboardSyncBtn").addEventListener("click", () => {
    document.getElementById("syncDefaultBtn").click();
  });

  document.getElementById("dismissOnboardingBtn").addEventListener("click", async () => {
    document.getElementById("onboardingCard").hidden = true;
    await persistSettings({ onboarding_dismissed: true }).catch(() => {});
  });

  document.getElementById("refreshAnalyticsBtn")?.addEventListener("click", () => loadAnalytics());

  document.getElementById("markAllReadBtn")?.addEventListener("click", async () => {
    await api("/api/notifications/read-all", { method: "POST" });
    await loadNotifications();
  });

  const triggerAutopilot = async () => {
    setStatus("autopilotStatus", "Running Autopilot cycle...");
    try {
      const run = await api("/api/autopilot/run", { method: "POST" });
      setStatus("autopilotStatus", run.summary || "Autopilot completed.");
      await Promise.all([
        loadJobs(),
        loadDigest(),
        loadAutoApply(),
        loadApplications(),
        loadAnalytics(),
        loadNotifications(),
        refreshStats(),
      ]);
    } catch (err) {
      setStatus("autopilotStatus", `Autopilot failed: ${err.message}`, true);
    }
  };
  document.getElementById("apRunNowBtn")?.addEventListener("click", triggerAutopilot);
  document.getElementById("runAutopilotQuickBtn")?.addEventListener("click", triggerAutopilot);

  document.getElementById("autopilotForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/autopilot/config", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          enabled: Boolean(document.getElementById("apEnabled")?.checked),
          interval_hours: Number(document.getElementById("apInterval")?.value || 6),
          run_auto_apply: Boolean(document.getElementById("apAutoApply")?.checked),
          eml_watch_dir: (document.getElementById("apEmlDir")?.value || "").trim(),
        }),
      });
      setStatus("autopilotStatus", "Autopilot schedule saved.");
    } catch (err) {
      setStatus("autopilotStatus", `Save failed: ${err.message}`, true);
    }
  });

  // ---- Visual CV Studio listeners ----
  for (const id of [
    "profName",
    "profHeadline",
    "profSkills",
    "profLanguages",
    "secSummary",
    "secContact",
    "secExperience",
    "secProjects",
    "secEducation",
    "secCertifications",
  ]) {
    document.getElementById(id)?.addEventListener("input", () => renderCvStudioPreview());
  }

  document.getElementById("cvDesignLayout")?.addEventListener("change", (e) => {
    if (!state.cvDesign) return;
    state.cvDesign.layout = e.target.value;
    renderCvStudioPreview();
  });
  document.getElementById("cvDesignAccent")?.addEventListener("change", (e) => {
    if (!state.cvDesign) return;
    state.cvDesign.accent_theme = e.target.value;
    renderCvStudioPreview();
  });
  document.getElementById("cvDesignFont")?.addEventListener("change", (e) => {
    if (!state.cvDesign) return;
    state.cvDesign.font_family = e.target.value;
    renderCvStudioPreview();
  });
  document.getElementById("cvDesignDensity")?.addEventListener("change", (e) => {
    if (!state.cvDesign) return;
    state.cvDesign.density = e.target.value;
    renderCvStudioPreview();
  });
  document.getElementById("cvDesignLang")?.addEventListener("change", (e) => {
    if (!state.cvDesign) return;
    state.cvDesign.language = e.target.value;
    renderCvStudioPreview();
  });
  document.getElementById("cvPhotoShape")?.addEventListener("change", (e) => {
    if (!state.cvDesign) return;
    state.cvDesign.photo_shape = e.target.value;
    renderCvStudioPreview();
  });
  document.getElementById("cvShowPhoto")?.addEventListener("change", (e) => {
    if (!state.cvDesign) return;
    state.cvDesign.show_photo = Boolean(e.target.checked);
    renderCvStudioPreview();
  });

  document.getElementById("cvDesignSaveBtn")?.addEventListener("click", async () => {
    if (!state.cvDesign) return;
    setStatus("cvStudioStatus", "Saving Visual CV design...");
    try {
      const res = await api("/api/cv-studio/design", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(state.cvDesign),
      });
      state.cvDesign = res.design;
      setStatus("cvStudioStatus", "Visual CV design saved locally.");
      renderCvStudioPreview();
    } catch (err) {
      setStatus("cvStudioStatus", `Save failed: ${err.message}`, true);
    }
  });

  document.getElementById("cvPrintVisualBtn")?.addEventListener("click", () => {
    window.print();
  });

  document.getElementById("cvPhotoInput")?.addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    setStatus("cvStudioStatus", "Uploading photo locally...");
    try {
      const res = await api("/api/cv-studio/photo", { method: "POST", body: fd });
      state.cvDesign = res.design;
      const showEl = document.getElementById("cvShowPhoto");
      if (showEl) showEl.checked = true;
      setStatus("cvStudioStatus", "Photo saved locally.");
      renderCvStudioPreview();
    } catch (err) {
      setStatus("cvStudioStatus", `Photo upload failed: ${err.message}`, true);
    }
  });

  document.getElementById("cvPhotoRemoveBtn")?.addEventListener("click", async () => {
    try {
      const res = await api("/api/cv-studio/photo", { method: "DELETE" });
      state.cvDesign = res.design;
      setStatus("cvStudioStatus", "Photo removed.");
      renderCvStudioPreview();
    } catch (err) {
      setStatus("cvStudioStatus", `Could not remove photo: ${err.message}`, true);
    }
  });

  document.getElementById("cvWebcamStartBtn")?.addEventListener("click", async () => {
    if (!navigator.mediaDevices?.getUserMedia) {
      setStatus("cvStudioStatus", "Webcam not supported in this browser.", true);
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ video: { width: 480, height: 480 } });
      state.webcamStream = stream;
      const video = document.getElementById("cvWebcamVideo");
      video.srcObject = stream;
      video.hidden = false;
      document.getElementById("cvWebcamCaptureBtn").hidden = false;
      document.getElementById("cvWebcamStopBtn").hidden = false;
      setStatus("cvStudioStatus", "Camera ready. Click Capture to take your CV photo.");
    } catch (err) {
      setStatus("cvStudioStatus", `Camera access denied: ${err.message}`, true);
    }
  });

  document.getElementById("cvWebcamStopBtn")?.addEventListener("click", () => {
    stopCvWebcam();
    setStatus("cvStudioStatus", "Camera stopped.");
  });

  document.getElementById("cvWebcamCaptureBtn")?.addEventListener("click", async () => {
    const video = document.getElementById("cvWebcamVideo");
    const canvas = document.getElementById("cvWebcamCanvas");
    if (!video || !canvas || !state.webcamStream) return;
    const size = Math.min(video.videoWidth || 320, video.videoHeight || 320);
    const sx = Math.max(0, ((video.videoWidth || 320) - size) / 2);
    const sy = Math.max(0, ((video.videoHeight || 320) - size) / 2);
    canvas.width = 320;
    canvas.height = 320;
    const ctx = canvas.getContext("2d");
    ctx.drawImage(video, sx, sy, size, size, 0, 0, 320, 320);
    stopCvWebcam();
    canvas.toBlob(async (blob) => {
      if (!blob) return;
      const fd = new FormData();
      fd.append("file", new File([blob], "webcam-photo.jpg", { type: "image/jpeg" }));
      try {
        const res = await api("/api/cv-studio/photo", { method: "POST", body: fd });
        state.cvDesign = res.design;
        const showEl = document.getElementById("cvShowPhoto");
        if (showEl) showEl.checked = true;
        setStatus("cvStudioStatus", "Webcam photo captured and saved locally.");
        renderCvStudioPreview();
      } catch (err) {
        setStatus("cvStudioStatus", `Capture save failed: ${err.message}`, true);
      }
    }, "image/jpeg", 0.9);
  });

  document.getElementById("searchForm").addEventListener("submit", (e) => {
    e.preventDefault();
    loadJobs();
  });
  document.getElementById("searchLiveBtn")?.addEventListener("click", () => {
    searchJobsLive();
  });
  document.getElementById("filterSort")?.addEventListener("change", () => loadJobs());

  document.querySelectorAll("#quickFilters .chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      const mode = chip.dataset.quick;
      document.querySelectorAll("#quickFilters .chip").forEach((c) => c.classList.remove("active"));
      if (mode === "reset" || mode === "all") {
        document.getElementById("searchQuery").value = "";
        document.getElementById("filterWorkModel").value = "";
        document.getElementById("filterCountry").value = "";
        document.getElementById("filterSort").value = "score";
        document.getElementById("filterShortlist").checked = false;
        document.getElementById("filterDuplicates").checked = false;
        document.querySelector('#quickFilters .chip[data-quick="all"]')?.classList.add("active");
      } else if (mode === "DE" || mode === "CH" || mode === "AT") {
        document.getElementById("filterCountry").value = mode;
        chip.classList.add("active");
      } else if (mode === "remote") {
        document.getElementById("filterWorkModel").value = "remote";
        chip.classList.add("active");
      } else if (mode === "newest") {
        document.getElementById("filterSort").value = "opened_at";
        chip.classList.add("active");
      }
      loadJobs();
    });
  });

  document.getElementById("syncDefaultBtn").addEventListener("click", async () => {
    if (!state.sources.length) {
      setStatus("jobsStatus", "No sources configured. Add one in Sources & Queue.", true);
      return;
    }
    const first = state.sources.find((s) => s.enabled) || state.sources[0];
    const limit = state.settings?.default_sync_limit || 25;
    setStatus("jobsStatus", `Syncing ${first.name}...`);
    try {
      const res = await api(`/api/sources/${first.id}/sync?limit=${limit}`, { method: "POST" });
      setStatus(
        "jobsStatus",
        `Synced ${res.fetched} jobs (${res.inserted} new, ${res.duplicates} duplicates)`
      );
      await Promise.all([loadJobs(), refreshStats(), loadSources(), loadDigest()]);
    } catch (err) {
      setStatus("jobsStatus", `Sync failed: ${err.message}`, true);
    }
  });

  document.getElementById("syncAllBtn")?.addEventListener("click", async () => {
    const enabled = state.sources.filter((s) => s.enabled && s.adapter_type !== "manual");
    if (!enabled.length) {
      setStatus("sourcesStatus", "No enabled external sources to sync.", true);
      return;
    }
    const btn = document.getElementById("syncAllBtn");
    btn.disabled = true;
    const limit = state.settings?.default_sync_limit || 25;
    let totalNew = 0;
    let okCount = 0;
    for (let i = 0; i < enabled.length; i += 1) {
      const src = enabled[i];
      setStatus("sourcesStatus", `Syncing ${i + 1}/${enabled.length}: ${src.name}...`);
      try {
        const res = await api(`/api/sources/${src.id}/sync?limit=${limit}`, { method: "POST" });
        totalNew += Number(res.inserted || 0);
        okCount += 1;
      } catch {
        // Individual failure is persisted on the source card; keep going.
      }
    }
    setStatus(
      "sourcesStatus",
      `Finished syncing ${okCount}/${enabled.length} enabled sources (${totalNew} new jobs).`
    );
    btn.disabled = false;
    await Promise.all([loadSources(), loadJobs(), refreshStats(), loadDigest()]);
  });

  document.getElementById("cvUploadForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const formData = new FormData();
    const fileInput = document.getElementById("cvFileInput");
    const textInput = document.getElementById("cvTextInput");
    if (fileInput.files.length) {
      formData.append("file", fileInput.files[0]);
    } else if (textInput.value.trim()) {
      formData.append("text", textInput.value.trim());
    } else {
      setStatus("cvImportStatus", "Select a PDF/DOCX/text file or paste CV text.", true);
      return;
    }
    try {
      const res = await api("/api/profile/import-cv", { method: "POST", body: formData });
      const stacks = (res.extracted.detected_stacks || []).join(", ");
      const stackSuffix = stacks ? ` · Stacks: ${stacks}` : "";
      setStatus(
        "cvImportStatus",
        `Extracted ${res.extracted.skills_count} factual skills (${res.extracted.source_format || "text"})${stackSuffix}.`
      );
      await Promise.all([loadProfile(), refreshStats()]);
    } catch (err) {
      setStatus("cvImportStatus", `Import error: ${err.message}`, true);
    }
  });

  document.getElementById("cvSectionsForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const splitLines = (id) =>
      (document.getElementById(id)?.value || "")
        .split("\n")
        .map((line) => line.trim())
        .filter(Boolean);
    try {
      await api("/api/profile/cv-sections", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          summary: (document.getElementById("secSummary")?.value || "").trim(),
          contact: splitLines("secContact"),
          experience: splitLines("secExperience"),
          projects: splitLines("secProjects"),
          education: splitLines("secEducation"),
          certifications: splitLines("secCertifications"),
        }),
      });
      setStatus("cvSectionsStatus", "Canonical CV sections saved.");
      await loadProfile();
    } catch (err) {
      setStatus("cvSectionsStatus", `Save failed: ${err.message}`, true);
    }
  });

  const readAutoApplyForm = () => ({
    min_match_score: Number(document.getElementById("aaMinScore")?.value || 70),
    min_skill_match_percent: Number(document.getElementById("aaMinSkills")?.value || 60),
    max_applications_per_run: Number(document.getElementById("aaMaxPerRun")?.value || 10),
    require_work_model_match: Boolean(document.getElementById("aaReqWorkModel")?.checked),
    require_language_match: Boolean(document.getElementById("aaReqLang")?.checked),
    require_location_match: Boolean(document.getElementById("aaReqLoc")?.checked),
    exclude_keywords: (document.getElementById("aaExclude")?.value || "")
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean),
  });

  document.getElementById("autoApplyConfigForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/auto-apply/config", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(readAutoApplyForm()),
      });
      setStatus("autoApplyStatus", "Auto-Apply policy saved.");
    } catch (err) {
      setStatus("autoApplyStatus", `Save failed: ${err.message}`, true);
    }
  });

  document.getElementById("aaPreviewBtn")?.addEventListener("click", async () => {
    setStatus("autoApplyStatus", "Evaluating active jobs...");
    try {
      const res = await api("/api/auto-apply/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(readAutoApplyForm()),
      });
      setStatus(
        "autoApplyStatus",
        `Eligible: ${res.eligible_count} (will prepare ${res.will_prepare_count}), skipped: ${res.skipped_count} of ${res.evaluated_count} active jobs.`
      );
      const box = document.getElementById("autoApplyPreview");
      box.replaceChildren();
      for (const item of res.eligible) {
        const row = document.createElement("div");
        row.className = "sub-card";
        row.textContent = `${item.title} — ${item.company} · Match ${item.match_score}% · Skills ${item.skill_match_percent}%`;
        box.appendChild(row);
      }
    } catch (err) {
      setStatus("autoApplyStatus", `Preview failed: ${err.message}`, true);
    }
  });

  document.getElementById("aaRunBtn")?.addEventListener("click", async () => {
    setStatus("autoApplyStatus", "Preparing tailored CVs & cover letters...");
    try {
      const run = await api("/api/auto-apply/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(readAutoApplyForm()),
      });
      setStatus(
        "autoApplyStatus",
        `Run #${run.id} prepared ${run.prepared_count} tailored application(s). Review below and type CONFIRM SEND to mark sent.`
      );
      await Promise.all([
        loadAutoApply(),
        loadApplications(),
        loadAnalytics(),
        loadCvRevisions(),
        loadNotifications(),
        refreshStats(),
      ]);
    } catch (err) {
      setStatus("autoApplyStatus", `Auto-Apply failed: ${err.message}`, true);
    }
  });

  const applyCountry = async (autoStack) => {
    const country = document.getElementById("countryPackSelect")?.value || "DE";
    setStatus("presetsStatus", `Applying ${country} defaults...`);
    try {
      const res = await api("/api/sources/presets/country", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ country, include_global: true, auto_stack: autoStack }),
      });
      const extra =
        autoStack && Array.isArray(res.stack_sources) && res.stack_sources.length
          ? ` + stack feeds: ${res.stack_sources.map((x) => x.name).join(", ")}`
          : "";
      setStatus(
        "presetsStatus",
        `Enabled packs for ${res.country}: ${res.packs_enabled.join(", ")}${extra}.`
      );
      await Promise.all([loadPresetPacks(), loadSources(), refreshStats()]);
    } catch (err) {
      setStatus("presetsStatus", `Could not apply defaults: ${err.message}`, true);
    }
  };
  document.getElementById("applyCountryPackBtn")?.addEventListener("click", () => applyCountry(false));
  document.getElementById("autoStackPackBtn")?.addEventListener("click", () => applyCountry(true));

  document.getElementById("jobAlertForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    setStatus("alertImportStatus", "Parsing job alert...");
    try {
      const res = await api("/api/jobs/import-alerts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          subject: document.getElementById("alertSubject").value.trim(),
          source_hint: document.getElementById("alertSourceHint").value,
          body: document.getElementById("alertBody").value.trim(),
        }),
      });
      setStatus(
        "alertImportStatus",
        `Imported ${res.imported} ${res.provider} job(s) (${res.inserted} new, ${res.duplicates} duplicates) and screened against your CV.`
      );
      document.getElementById("jobAlertForm").reset();
      await Promise.all([loadSources(), loadJobs(), refreshStats(), loadDigest()]);
    } catch (err) {
      setStatus("alertImportStatus", `Import failed: ${err.message}`, true);
    }
  });

  document.getElementById("profileForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const splitList = (val) => val.split(",").map((s) => s.trim()).filter(Boolean);
    const salaryVal = document.getElementById("profSalary").value;
    await api("/api/profile", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        display_name: document.getElementById("profName").value.trim(),
        headline: document.getElementById("profHeadline").value.trim(),
        skills: splitList(document.getElementById("profSkills").value),
        languages: splitList(document.getElementById("profLanguages").value),
        remote_rule: document.getElementById("profRemoteRule").value,
        country: document.getElementById("profCountry").value.trim(),
        max_travel_percent: Number(document.getElementById("profTravel").value || 0),
        salary_min: salaryVal ? Number(salaryVal) : null,
      }),
    });
    setStatus("profileSaveStatus", "Profile saved.");
    await Promise.all([loadProfile(), refreshStats()]);
  });

  let detected = null;
  const detectAddBtn = document.getElementById("detectAddBtn");
  const runDetect = async (add) => {
    const url = document.getElementById("detectUrl").value.trim();
    setStatus("detectStatus", add ? "Adding..." : "Detecting...");
    try {
      const res = await api("/api/sources/detect", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url, add }),
      });
      detected = res.detected && res.validation.ok ? res : null;
      detectAddBtn.disabled = !detected || res.added;
      const note = res.detected ? `${res.message} ${res.validation.message}` : res.message;
      setStatus("detectStatus", note, !res.detected || !res.validation.ok);
      if (res.added || res.source_id) {
        await Promise.all([loadSources(), loadPresetPacks(), refreshStats()]);
      }
    } catch (err) {
      detected = null;
      detectAddBtn.disabled = true;
      setStatus("detectStatus", `Detection failed: ${err.message}`, true);
    }
  };
  document.getElementById("detectSourceForm").addEventListener("submit", (e) => {
    e.preventDefault();
    runDetect(false);
  });
  detectAddBtn.addEventListener("click", () => runDetect(true));

  document.getElementById("addSourceForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const adapter = document.getElementById("srcAdapter").value;
    const rawVal = document.getElementById("srcConfigValue").value.trim();
    const config = {};
    if (adapter === "greenhouse") {
      config.board_token = rawVal;
    } else if (
      adapter === "lever" ||
      adapter === "personio" ||
      adapter === "ashby" ||
      adapter === "smartrecruiters" ||
      adapter === "workable"
    ) {
      config.company = rawVal;
    } else if (adapter === "bundesagentur") {
      config.was = rawVal;
      config.homeoffice = true;
    } else if (adapter === "jobicy") {
      if (rawVal) config.geo = rawVal;
    } else if (adapter === "himalayas") {
      if (rawVal) config.country = rawVal.toUpperCase();
    } else if (adapter === "remoteok") {
      // no extra config required
    } else if (adapter === "themuse") {
      if (rawVal) config.location = rawVal;
    } else if (adapter === "adzuna") {
      config.what = rawVal;
      config.country = (state.profile?.country || "de").toLowerCase();
    } else if (adapter === "jooble") {
      config.keywords = rawVal;
      config.country = (state.profile?.country || "DE").toUpperCase();
    } else if (rawVal) {
      config.url = rawVal;
    }
    try {
      await api("/api/sources", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: document.getElementById("srcName").value.trim(),
          adapter_type: adapter,
          config,
          rate_limit_seconds: Number(document.getElementById("srcRateLimit").value || 2.0),
          enabled: true,
        }),
      });
      setStatus("sourceAddStatus", "Source added.");
      document.getElementById("addSourceForm").reset();
      await Promise.all([loadSources(), refreshStats()]);
    } catch (err) {
      setStatus("sourceAddStatus", `Could not add source: ${err.message}`, true);
    }
  });

  document.getElementById("interviewForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const appId = Number(document.getElementById("ivAppSelect").value);
    if (!appId) {
      setStatus("ivStatus", "Draft an application first.", true);
      return;
    }
    try {
      await api("/api/interviews", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          application_id: appId,
          scheduled_for: document.getElementById("ivDate").value,
          interview_type: document.getElementById("ivType").value,
          location_or_link: document.getElementById("ivLocation").value.trim(),
          notes: document.getElementById("ivNotes").value.trim(),
        }),
      });
      setStatus("ivStatus", "Interview scheduled.");
      document.getElementById("interviewForm").reset();
      await Promise.all([loadInterviews(), loadAnalytics()]);
    } catch (err) {
      setStatus("ivStatus", err.message, true);
    }
  });

  document.getElementById("emailImportForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const appIdVal = document.getElementById("emAppSelect").value;
    try {
      const res = await api("/api/emails/import", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          application_id: appIdVal ? Number(appIdVal) : null,
          subject: document.getElementById("emSubject").value.trim(),
          sender: document.getElementById("emSender").value.trim(),
          body: document.getElementById("emBody").value.trim(),
        }),
      });
      setStatus("emStatus", `Classified as: ${res.classification}`);
      document.getElementById("emailImportForm").reset();
      await Promise.all([loadApplications(), loadAnalytics()]);
    } catch (err) {
      setStatus("emStatus", err.message, true);
    }
  });

  document.getElementById("settingsForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await persistSettings({
        theme: document.getElementById("setTheme").value,
        default_sync_limit: Number(document.getElementById("setSyncLimit").value || 25),
        auto_score_on_sync: document.getElementById("setAutoScore").value === "true",
        browser_engine: document.getElementById("setBrowserEngine").value,
      });
      setStatus("settingsStatus", "Preferences saved.");
    } catch (err) {
      setStatus("settingsStatus", err.message, true);
    }
  });

  document.getElementById("restoreForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fileInput = document.getElementById("restoreFileInput");
    if (!fileInput.files.length) {
      setStatus("backupStatus", "Select a JSON backup file first.", true);
      return;
    }
    try {
      const text = await fileInput.files[0].text();
      const payload = JSON.parse(text);
      const preview = await api("/api/restore/json?dry_run=true", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const fmt = (c) => `${c.jobs} jobs, ${c.applications} applications, ${c.interviews} interviews`;
      if (
        !window.confirm(
          `Restore will REPLACE your current data (${fmt(preview.current)}) with the backup (${fmt(preview.backup)}).\n\nA safety copy of the current data is saved automatically first. Continue?`
        )
      ) {
        setStatus("backupStatus", "Restore cancelled. Nothing was changed.");
        return;
      }
      const counts = await api("/api/restore/json", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      setStatus(
        "backupStatus",
        `Restored ${counts.jobs || 0} jobs and ${counts.applications || 0} applications. Safety copy: ${counts.pre_restore_backup}`
      );
      await Promise.all([
        loadSettings(),
        loadProfile(),
        loadCvStudio(),
        loadCvRevisions(),
        loadAutoApply(),
        loadAutopilot(),
        loadBlockedCompanies(),
        loadNotifications(),
        loadSources(),
        loadQueue(),
        loadJobs(),
        loadDigest(),
        loadApplications(),
        loadAnalytics(),
        loadInterviews(),
        refreshStats(),
      ]);
    } catch (err) {
      setStatus("backupStatus", `Restore failed: ${err.message}`, true);
    }
  });

  await Promise.allSettled([
    loadSettings(),
    loadProfile(),
    loadCvStudio(),
    loadCvRevisions(),
    loadAutoApply(),
    loadAutopilot(),
    loadNotifications(),
    loadDigest(),
    loadAnalytics(),
  ]);
  const results = await Promise.allSettled([
    refreshStats(),
    loadSources(),
    loadPresetPacks(),
    loadQueue(),
    loadJobs(),
    loadApplications(),
    loadInterviews(),
  ]);
  if (results.some((r) => r.status === "rejected")) {
    setStatus("jobsStatus", "Data unavailable: the local server could not be reached.", true);
  }
  setInterval(() => loadNotifications().catch(() => {}), 30000);
});

// ---- Updates (server talks to GitHub; the page only calls /api/update/*) ----
const UPDATE_MESSAGES = {
  private: "Updates unavailable: repository is private, add an access token below.",
  offline: "Could not reach GitHub. Try again later.",
  up_to_date: "You are on the latest version.",
  skipped: "You skipped the available version.",
};

async function initUpdates() {
  const $ = (id) => document.getElementById(id);
  if (!$("updCheckBtn")) return;
  const dlg = $("updateDialog");
  let offered = null;
  const post = (path, body) => api(path, {
    method: body === undefined ? "POST" : "PUT",
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const offer = (info) => {
    offered = info.latest;
    $("updTitle").textContent = "Update available";
    $("updVersions").textContent = `YasCareer ${info.current} \u2192 ${info.latest}`;
    $("updNotes").textContent = info.notes || "No release notes.";
    $("updDialogStatus").textContent = "";
    if (typeof dlg.showModal === "function" && !dlg.open) dlg.showModal();
  };
  const refresh = async () => {
    const st = await api("/api/update/status");
    $("updCurrent").textContent = st.current;
    $("updAuto").checked = st.update_auto_check;
    $("updBeta").checked = st.update_beta_channel;
    $("updRollbackBtn").hidden = !st.pending;
    if (st.pending) {
      setStatus("updStatus", `Update to ${st.pending.to} did not complete. You can restore the data backup.`, true);
    }
    return st;
  };
  const check = async (manual) => {
    const info = await api(`/api/update/check?manual=${manual}`, { method: "POST" });
    if (info.status === "available") {
      offer(info);
      if (manual) setStatus("updStatus", `Version ${info.latest} is available.`);
    } else if (manual) {
      setStatus("updStatus", UPDATE_MESSAGES[info.status] || "No update.", info.status === "private" || info.status === "offline");
    }
  };
  $("updCheckBtn").addEventListener("click", () => check(true).catch((e) => setStatus("updStatus", e.message, true)));
  for (const [id, key] of [["updAuto", "update_auto_check"], ["updBeta", "update_beta_channel"]]) {
    $(id).addEventListener("change", () => post("/api/update/prefs", { [key]: $(id).checked }).catch((e) => setStatus("updStatus", e.message, true)));
  }
  $("updTokenSave").addEventListener("click", async () => {
    try {
      await post("/api/update/token", { token: $("updToken").value });
      $("updToken").value = "";
      setStatus("updStatus", "Token saved on this device.");
    } catch (e) { setStatus("updStatus", e.message, true); }
  });
  $("updTokenClear").addEventListener("click", async () => {
    await post("/api/update/token", { token: null });
    setStatus("updStatus", "Token removed.");
  });
  $("updRollbackBtn").addEventListener("click", async () => {
    try {
      const r = await api("/api/update/rollback", { method: "POST" });
      setStatus("updStatus", `Data restored. To go back to the old version run: ${r.reinstall}`);
      $("updRollbackBtn").hidden = true;
    } catch (e) { setStatus("updStatus", e.message, true); }
  });
  $("updLater").addEventListener("click", () => dlg.close());
  $("updSkip").addEventListener("click", async () => {
    await post("/api/update/skip", { version: offered }).catch(() => {});
    dlg.close();
  });
  $("updNow").addEventListener("click", async () => {
    $("updNow").disabled = true;
    setStatus("updDialogStatus", "Downloading and verifying\u2026");
    try {
      const r = await api("/api/update/apply", { method: "POST" });
      setStatus("updDialogStatus", `${r.status === "downloaded" ? `Downloaded and verified ${r.to}. Open this installer to finish: ${r.path}` : `Installed ${r.to}. Restart YasCareer to finish.`} Your data was not changed.`);
    } catch (e) {
      setStatus("updDialogStatus", e.message, true);
      $("updNow").disabled = false;
    }
  });
  try {
    await refresh();
    await check(false);
  } catch (_) { /* offline or server down: stay quiet */ }
}
document.addEventListener("DOMContentLoaded", initUpdates);

// ---- Rating (local only) + "Open with" inbox ----
const STAR_PATH = "M12 2.8l2.9 6 6.6.9-4.8 4.6 1.2 6.5L12 17.6l-5.9 3.2 1.2-6.5L2.5 9.7l6.6-.9z";

function makeStars(group, onPick) {
  const rtl = () => getComputedStyle(group).direction === "rtl";
  const btns = [1, 2, 3, 4, 5].map((n) => {
    const b = document.createElement("button");
    b.type = "button";
    b.setAttribute("role", "radio");
    b.setAttribute("aria-label", `${n} ${n === 1 ? "star" : "stars"}`);
    b.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${STAR_PATH}"/></svg>`;
    b.addEventListener("click", () => onPick(n));
    b.addEventListener("keydown", (e) => {
      const step = { ArrowRight: rtl() ? -1 : 1, ArrowLeft: rtl() ? 1 : -1, ArrowUp: 1, ArrowDown: -1 }[e.key];
      if (!step) return;
      e.preventDefault();
      const next = btns[Math.min(4, Math.max(0, n - 1 + step))];
      next.focus();
      onPick(Number(next.getAttribute("aria-label")[0]));
    });
    group.append(b);
    return b;
  });
  return (value) => btns.forEach((b, i) => {
    b.classList.toggle("is-on", i < (value || 0));
    b.setAttribute("aria-checked", String(i + 1 === value));
    b.tabIndex = i + 1 === (value || 1) ? 0 : -1;
  });
}

async function initRating() {
  const $ = (id) => document.getElementById(id);
  if (!$("ratingPanel")) return;
  const send = (method, path, body) => api(path, {
    method, headers: { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body),
  });
  const dlg = $("ratingDialog");
  const sets = [];
  const show = (r) => {
    $("ratVersion").textContent = r.version;
    sets.forEach((f) => f(r.stars));
    for (const id of ["ratStar", "ratDlgStar"]) $(id).href = r.star_url;
    for (const id of ["ratReview", "ratDlgReview"]) $(id).href = r.review_url;
    const rated = r.rated_version === r.version;
    $("ratFollow").hidden = !rated;
    $("ratDlgFollow").hidden = !rated;
  };
  const pick = async (n) => {
    try {
      show(await send("PUT", "/api/rating", { stars: n }));
      setStatus("ratStatus", `Thanks. Saved ${n} of 5 on this device.`);
      setStatus("ratDlgStatus", "");
    } catch (e) {
      for (const id of ["ratStatus", "ratDlgStatus"]) setStatus(id, `Your rating was not saved: ${e.message}`, true);
    }
  };
  document.querySelectorAll("[data-stars]").forEach((g) => sets.push(makeStars(g, pick)));
  let r = await api("/api/rating");
  show(r);
  const close = (never) => { dlg.close(); send("POST", "/api/rating/prompted", { never }).catch(() => {}); };
  $("ratLater").addEventListener("click", () => close(false));
  $("ratNever").addEventListener("click", () => close(true));
  if (r.show_prompt) {
    setTimeout(async () => {
      if (document.querySelector("dialog[open]") || typeof dlg.showModal !== "function") return;
      dlg.showModal();
      await send("POST", "/api/rating/prompted", { never: false }).catch(() => {});
    }, 20000);
  }
}

async function initInbox() {
  const $ = (id) => document.getElementById(id);
  const dlg = $("openFileDialog");
  if (!dlg) return;
  let current = null;
  const poll = async () => {
    if (dlg.open) return;
    let items;
    try { items = await api("/api/inbox"); } catch (_) { return; }
    if (!items.length || document.querySelector("dialog[open]")) return;
    current = items[0];
    $("ofText").textContent = current.kind === "cv"
      ? `"${current.name}" was opened with YasCareer. Load it into the CV import? Nothing is imported until you confirm there.`
      : `"${current.name}" was opened with YasCareer. Load it into the backup restore? You will see a preview before anything changes.`;
    dlg.showModal();
  };
  const drop = () => api(`/api/inbox/${current.id}`, { method: "DELETE" }).catch(() => {});
  $("ofDismiss").addEventListener("click", async () => { await drop(); dlg.close(); });
  $("ofLoad").addEventListener("click", async () => {
    const f = current;
    try {
      const res = await fetch(`/api/inbox/${f.id}/content`);
      if (!res.ok) throw new Error("The file can no longer be read.");
      const ext = f.name.split(".").pop().toLowerCase();
      const type = {
        pdf: "application/pdf",
        docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        json: "application/json",
      }[ext] || "text/plain";
      const dt = new DataTransfer();
      dt.items.add(new File([await res.blob()], f.name, { type }));
      const isCv = f.kind === "cv";
      document.querySelector(`[data-view="${isCv ? "profile" : "settings"}"]`).click();
      $(isCv ? "cvFileInput" : "restoreFileInput").files = dt.files;
      setStatus(isCv ? "cvImportStatus" : "backupStatus",
        isCv ? `Loaded ${f.name}. Press "Parse into profile" to import.` : `Loaded ${f.name}. Press "Restore JSON backup" to preview.`);
      await drop();
      dlg.close();
    } catch (e) {
      setStatus("ofText", e.message, true);
    }
  });
  poll();
  setInterval(poll, 4000);
  window.addEventListener("focus", poll);
}
function isEmbeddedWebView() {
  return (
    Boolean(window.Capacitor) ||
    Boolean(window.navigator.standalone) ||
    /; wv\)/i.test(navigator.userAgent) ||
    (/iPhone|iPad|iPod/i.test(navigator.userAgent) && !/Safari\//i.test(navigator.userAgent))
  );
}
// Embedded WKWebView/Android WebView ignores target="_blank" without a popup delegate.
document.addEventListener("click", (ev) => {
  const link = ev.target.closest('a[target="_blank"][href^="/api/"]');
  if (link && isEmbeddedWebView()) {
    ev.preventDefault();
    window.location.href = link.href;
  }
});
document.addEventListener("DOMContentLoaded", () => { initRating().catch(() => {}); initInbox(); });
