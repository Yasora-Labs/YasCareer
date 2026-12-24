-- 006_precision_autopilot_prep.sql: Dismiss/blocklist, Autopilot, interview prep, notifications

CREATE TABLE IF NOT EXISTS dismissed_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    dedupe_key TEXT NOT NULL DEFAULT '',
    company_norm TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT 'dismissed',
    block_company INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_dismissed_jobs_company ON dismissed_jobs(company_norm);
CREATE INDEX IF NOT EXISTS idx_dismissed_jobs_dedupe ON dismissed_jobs(dedupe_key);

CREATE TABLE IF NOT EXISTS autopilot_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trigger TEXT NOT NULL DEFAULT 'manual',
    status TEXT NOT NULL DEFAULT 'ok',
    sources_synced INTEGER NOT NULL DEFAULT 0,
    jobs_inserted INTEGER NOT NULL DEFAULT 0,
    jobs_scored INTEGER NOT NULL DEFAULT 0,
    auto_apply_run_id INTEGER REFERENCES auto_apply_runs(id) ON DELETE SET NULL,
    eml_imported INTEGER NOT NULL DEFAULT 0,
    summary TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS interview_preps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    application_id INTEGER REFERENCES applications(id) ON DELETE SET NULL,
    company TEXT NOT NULL DEFAULT '',
    role_title TEXT NOT NULL DEFAULT '',
    language TEXT NOT NULL DEFAULT 'en',
    brief_json TEXT NOT NULL DEFAULT '{}',
    brief_markdown TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_interview_preps_job ON interview_preps(job_id, id DESC);

CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL DEFAULT 'info',
    title TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT '',
    entity_type TEXT,
    entity_id INTEGER,
    is_read INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_notifications_unread ON notifications(is_read, id DESC);
