const state = {
  view: "discover",
  sources: [],
};

async function api(path, options = {}) {
  const res = await fetch(path, options);
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || "Request failed");
  }
  return res.json();
}

function setStatus(id, text) {
  const el = document.getElementById(id);
  if (el) el.textContent = text;
}

async function refreshStats() {
  const s = await api("/api/stats");
  document.getElementById("statActive").textContent = s.active_jobs;
  document.getElementById("statShortlisted").textContent = s.shortlisted_jobs;
  document.getElementById("statDuplicates").textContent = s.duplicate_jobs;
  document.getElementById("statApps").textContent = s.applications_total;
}

async function loadJobs() {
  const q = document.getElementById("searchQuery").value.trim();
  const wm = document.getElementById("filterWorkModel").value;
  const country = document.getElementById("filterCountry").value.trim();
  const shortlisted = document.getElementById("filterShortlist").checked;
  const includeDup = document.getElementById("filterDuplicates").checked;

  const params = new URLSearchParams({
    query: q,
    work_model: wm,
    country,
    shortlisted_only: String(shortlisted),
    include_duplicates: String(includeDup),
  });
  const jobs = await api(`/api/jobs?${params.toString()}`);
  const list = document.getElementById("jobsList");
  list.innerHTML = "";

  if (!jobs.length) {
    setStatus("jobsStatus", "No matching jobs in local database yet. Use Sync authorized feed to fetch.");
    return;
  }
  setStatus("jobsStatus", `Showing ${jobs.length} jobs`);

  for (const job of jobs) {
    const card = document.createElement("article");
    card.className = "job-card glass-surface";
    const salaryText = job.salary_min ? `${job.salary_min} ${job.salary_currency || ""}` : "Salary undisclosed";
    const scoreText = job.score !== null && job.score !== undefined ? `Match ${Math.round(job.score)}%` : "Unscored";
    card.innerHTML = `
      <div class="job-header">
        <div>
          <h3 class="job-title"></h3>
          <div class="job-meta">
            <span></span>
            <span class="pill"></span>
            <span class="pill"></span>
            <span class="pill">${salaryText}</span>
          </div>
        </div>
        <span class="pill"><span class="dot"></span>${scoreText}</span>
      </div>
        <div class="job-actions">
        <button class="btn-secondary" data-action="shortlist" type="button">${job.shortlisted ? "Shortlisted" : "Shortlist"}</button>
        <button class="btn-secondary" data-action="save" type="button">${job.saved ? "Saved" : "Save"}</button>
        <button class="btn-secondary" data-action="draft" type="button">Draft application</button>
        <a class="btn-ghost" href="${job.canonical_url}" target="_blank" rel="noopener noreferrer">Open source</a>
      </div>
    `;
    card.querySelector(".job-title").textContent = job.title;
    const metaSpans = card.querySelectorAll(".job-meta > span");
    metaSpans[0].textContent = `${job.company} · ${job.location || "Location unspecified"}`;
    metaSpans[1].textContent = job.work_model;
    metaSpans[2].textContent = job.source_name || "Local";

    card.querySelector('[data-action="shortlist"]').addEventListener("click", async () => {
      await api(`/api/jobs/${job.id}/shortlist?shortlisted=${!job.shortlisted}`, { method: "POST" });
      await Promise.all([loadJobs(), refreshStats()]);
    });
    card.querySelector('[data-action="save"]').addEventListener("click", async () => {
      await api(`/api/jobs/${job.id}/save?saved=${!job.saved}`, { method: "POST" });
      await Promise.all([loadJobs(), refreshStats()]);
    });
    card.querySelector('[data-action="draft"]').addEventListener("click", async () => {
      await api("/api/applications", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ job_id: job.id, notes: "" }),
      });
      await Promise.all([loadApplications(), refreshStats()]);
      switchView("applications");
    });
    list.appendChild(card);
  }
}

async function loadProfile() {
  const p = await api("/api/profile");
  document.getElementById("profName").value = p.display_name || "";
  document.getElementById("profHeadline").value = p.headline || "";
  document.getElementById("profSkills").value = (p.skills || []).join(", ");
  document.getElementById("profLanguages").value = (p.languages || []).join(", ");
  document.getElementById("profRemoteRule").value = p.remote_rule || "remote_only";
  document.getElementById("profCountry").value = p.country || "DE";
  document.getElementById("profTravel").value = p.max_travel_percent ?? 0;
  document.getElementById("profSalary").value = p.salary_min ?? "";
}

async function loadSources() {
  const sources = await api("/api/sources");
  state.sources = sources;
  const container = document.getElementById("sourcesList");
  container.innerHTML = "";
  for (const s of sources) {
    const row = document.createElement("div");
    row.className = "job-card glass-surface";
    row.innerHTML = `
      <div class="job-header">
        <div>
          <h3 class="job-title"></h3>
          <div class="job-meta">
            <span>Adapter: ${s.adapter_type} · Rate limit: ${s.rate_limit_seconds}s</span>
            <span class="pill">Status: ${s.last_status}</span>
          </div>
        </div>
        <button class="btn-primary" type="button">Sync now</button>
      </div>
    `;
    row.querySelector(".job-title").textContent = s.name;
    row.querySelector("button").addEventListener("click", async () => {
      setStatus("jobsStatus", `Syncing ${s.name}...`);
      const res = await api(`/api/sources/${s.id}/sync?limit=25`, { method: "POST" });
      setStatus("jobsStatus", `Synced ${res.fetched} jobs (${res.inserted} new, ${res.duplicates} duplicates)`);
      await Promise.all([loadSources(), loadJobs(), refreshStats()]);
    });
    container.appendChild(row);
  }
}

function switchView(view) {
  state.view = view;
  document.querySelectorAll(".nav-item").forEach((b) => {
    b.classList.toggle("active", b.dataset.view === view);
  });
  document.querySelectorAll(".view-panel").forEach((p) => {
    p.classList.toggle("active", p.id === `view-${view}`);
  });
  const titles = {
    discover: "Discover",
    profile: "Profile & CV",
    sources: "Sources & Queue",
    applications: "Applications",
  };
  document.getElementById("pageTitle").textContent = titles[view] || "YasCareer";
}

document.addEventListener("DOMContentLoaded", async () => {
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });

  document.getElementById("themeToggle").addEventListener("click", (e) => {
    const html = document.documentElement;
    const next = html.getAttribute("data-theme") === "dark" ? "light" : "dark";
    html.setAttribute("data-theme", next);
    e.target.textContent = `Theme: ${next === "dark" ? "Dark" : "Light"}`;
  });

  document.getElementById("dirToggle").addEventListener("click", (e) => {
    const html = document.documentElement;
    const next = html.getAttribute("dir") === "ltr" ? "rtl" : "ltr";
    html.setAttribute("dir", next);
    e.target.textContent = `Dir: ${next.toUpperCase()}`;
  });

  document.getElementById("searchForm").addEventListener("submit", (e) => {
    e.preventDefault();
    loadJobs();
  });

  document.getElementById("syncDefaultBtn").addEventListener("click", async () => {
    if (!state.sources.length) return;
    const first = state.sources[0];
    setStatus("jobsStatus", `Syncing ${first.name}...`);
    try {
      const res = await api(`/api/sources/${first.id}/sync?limit=25`, { method: "POST" });
      setStatus("jobsStatus", `Synced ${res.fetched} jobs (${res.inserted} new, ${res.duplicates} duplicates)`);
      await Promise.all([loadJobs(), refreshStats(), loadSources()]);
    } catch (err) {
      setStatus("jobsStatus", `Sync failed: ${err.message}`);
    }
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
      setStatus("cvImportStatus", "Select a PDF/text file or paste CV text.");
      return;
    }
    try {
      const res = await api("/api/profile/import-cv", { method: "POST", body: formData });
      setStatus("cvImportStatus", `Extracted ${res.extracted.skills_count} factual skills.`);
      await loadProfile();
    } catch (err) {
      setStatus("cvImportStatus", `Import error: ${err.message}`);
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
  });

  await Promise.all([refreshStats(), loadSources(), loadQueue(), loadProfile(), loadJobs(), loadApplications()]);
});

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
    row.innerHTML = `
      <div class="job-header">
        <div>
          <h3 class="job-title">${item.job_type} #${item.id}</h3>
          <div class="job-meta">
            <span class="pill">Status: ${item.status}</span>
            <span>Attempts: ${item.attempts}/${item.max_attempts}</span>
            <span>Progress: ${item.progress_current}/${item.progress_total}</span>
          </div>
        </div>
        <div class="job-actions">
          <button class="btn-ghost" data-q="pause" type="button">Pause</button>
          <button class="btn-ghost" data-q="resume" type="button">Resume</button>
          <button class="btn-ghost" data-q="cancel" type="button">Cancel</button>
        </div>
      </div>
    `;
    row.querySelector('[data-q="pause"]').addEventListener("click", async () => {
      await api(`/api/queue/${item.id}/pause`, { method: "POST" }).catch(() => {});
      await loadQueue();
    });
    row.querySelector('[data-q="resume"]').addEventListener("click", async () => {
      await api(`/api/queue/${item.id}/resume`, { method: "POST" }).catch(() => {});
      await loadQueue();
    });
    row.querySelector('[data-q="cancel"]').addEventListener("click", async () => {
      await api(`/api/queue/${item.id}/cancel`, { method: "POST" }).catch(() => {});
      await loadQueue();
    });
    container.appendChild(row);
  }
}

async function loadApplications() {
  const apps = await api("/api/applications");
  const container = document.getElementById("applicationsList");
  if (!container) return;
  container.innerHTML = "";
  if (!apps.length) {
    container.innerHTML = '<p class="muted">No drafts yet. Open Discover and click Draft application on a job.</p>';
    return;
  }
  for (const app of apps) {
    const card = document.createElement("article");
    card.className = "job-card glass-surface";
    card.innerHTML = `
      <div class="job-header">
        <div>
          <h3 class="job-title"></h3>
          <div class="job-meta">
            <span class="pill">Stage: ${app.stage}</span>
            <span class="pill">${app.confirmation_receipt ? "Receipt: " + app.confirmation_receipt : "Unconfirmed draft"}</span>
          </div>
        </div>
        <a class="btn-ghost" href="/api/applications/${app.id}/export" target="_blank">Export Markdown</a>
      </div>
      <div class="field">
        <span>Cover letter draft (factual)</span>
        <textarea rows="4" readonly></textarea>
      </div>
      <div class="job-actions">
        ${app.confirmed_by_user ? "" : '<input type="text" placeholder="Type CONFIRM SEND" aria-label="Confirmation phrase" /><button class="btn-primary" data-action="confirm" type="button">Confirm &amp; mark sent</button>'}
      </div>
      <div class="status-line"></div>
    `;
    card.querySelector(".job-title").textContent = `${app.job_title} — ${app.job_company}`;
    card.querySelector("textarea").value = app.cover_letter_draft || "";
    const confirmBtn = card.querySelector('[data-action="confirm"]');
    if (confirmBtn) {
      confirmBtn.addEventListener("click", async () => {
        const phrase = card.querySelector('input[type="text"]').value.trim();
        const statusEl = card.querySelector(".status-line");
        try {
          await api(`/api/applications/${app.id}/submit`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ confirmed_by_user: true, confirmation_phrase: phrase }),
          });
          await Promise.all([loadApplications(), refreshStats()]);
        } catch (err) {
          statusEl.textContent = err.message;
        }
      });
    }
    container.appendChild(card);
  }
}
