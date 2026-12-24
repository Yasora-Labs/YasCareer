-- 005_auto_apply.sql: Auto-apply batch runs and per-job audit items

CREATE TABLE IF NOT EXISTS auto_apply_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mode TEXT NOT NULL DEFAULT 'assisted',
    status TEXT NOT NULL DEFAULT 'prepared',
    config_json TEXT NOT NULL DEFAULT '{}',
    evaluated_count INTEGER NOT NULL DEFAULT 0,
    eligible_count INTEGER NOT NULL DEFAULT 0,
    prepared_count INTEGER NOT NULL DEFAULT 0,
    confirmed_count INTEGER NOT NULL DEFAULT 0,
    skipped_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS auto_apply_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES auto_apply_runs(id) ON DELETE CASCADE,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    application_id INTEGER REFERENCES applications(id) ON DELETE SET NULL,
    cv_revision_id INTEGER REFERENCES cv_revisions(id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'prepared',
    match_score REAL,
    skill_match_percent REAL,
    reason TEXT NOT NULL DEFAULT '',
    apply_url TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_auto_apply_items_run ON auto_apply_items(run_id, id ASC);
