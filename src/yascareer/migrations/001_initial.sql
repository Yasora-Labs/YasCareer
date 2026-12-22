-- 001_initial.sql: Core YasCareer local-first SQLite schema

CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    display_name TEXT NOT NULL DEFAULT 'Candidate',
    headline TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    skills_json TEXT NOT NULL DEFAULT '[]',
    languages_json TEXT NOT NULL DEFAULT '[]',
    target_roles_json TEXT NOT NULL DEFAULT '[]',
    seniority TEXT NOT NULL DEFAULT 'mid',
    remote_rule TEXT NOT NULL DEFAULT 'remote_only',
    max_travel_percent INTEGER NOT NULL DEFAULT 0,
    country TEXT NOT NULL DEFAULT 'DE',
    salary_min INTEGER,
    salary_currency TEXT NOT NULL DEFAULT 'EUR',
    exclusions_json TEXT NOT NULL DEFAULT '[]',
    raw_cv_text TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS search_profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    preset_key TEXT,
    query TEXT NOT NULL DEFAULT '',
    country TEXT NOT NULL DEFAULT 'DE',
    remote_only INTEGER NOT NULL DEFAULT 1,
    no_travel INTEGER NOT NULL DEFAULT 1,
    languages_json TEXT NOT NULL DEFAULT '["en"]',
    min_salary INTEGER,
    weights_json TEXT NOT NULL DEFAULT '{"skills":0.4,"role":0.2,"work_model":0.15,"language":0.1,"location":0.1,"salary":0.05}',
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    adapter_type TEXT NOT NULL, -- arbeitnow | remotive | greenhouse | manual
    config_json TEXT NOT NULL DEFAULT '{}',
    rate_limit_seconds REAL NOT NULL DEFAULT 2.0,
    enabled INTEGER NOT NULL DEFAULT 1,
    last_run_at TEXT,
    last_status TEXT NOT NULL DEFAULT 'idle',
    last_error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id INTEGER REFERENCES sources(id) ON DELETE SET NULL,
    external_id TEXT,
    canonical_url TEXT NOT NULL,
    dedupe_key TEXT NOT NULL,
    duplicate_of_id INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    company TEXT NOT NULL,
    location TEXT NOT NULL DEFAULT '',
    country TEXT NOT NULL DEFAULT '',
    work_model TEXT NOT NULL DEFAULT 'unknown', -- remote | hybrid | onsite | unknown
    travel_required INTEGER, -- NULL = unknown, 0 = no, 1 = yes
    languages_json TEXT NOT NULL DEFAULT '[]',
    seniority TEXT NOT NULL DEFAULT 'unknown',
    salary_min INTEGER,
    salary_max INTEGER,
    salary_currency TEXT,
    description TEXT NOT NULL DEFAULT '',
    requirements_json TEXT NOT NULL DEFAULT '[]',
    posting_status TEXT NOT NULL DEFAULT 'active', -- active | stale | expired | blocked
    discovered_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    posted_at TEXT,
    score REAL,
    score_breakdown_json TEXT,
    saved INTEGER NOT NULL DEFAULT 0,
    shortlisted INTEGER NOT NULL DEFAULT 0,
    UNIQUE(canonical_url)
);

CREATE INDEX IF NOT EXISTS idx_jobs_dedupe_key ON jobs(dedupe_key);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(posting_status);
CREATE INDEX IF NOT EXISTS idx_jobs_score ON jobs(score DESC);

CREATE TABLE IF NOT EXISTS queue_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id INTEGER REFERENCES sources(id) ON DELETE CASCADE,
    job_type TEXT NOT NULL, -- fetch_source | verify_jobs | score_jobs
    status TEXT NOT NULL DEFAULT 'pending', -- pending | running | paused | completed | failed | cancelled
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    progress_current INTEGER NOT NULL DEFAULT 0,
    progress_total INTEGER NOT NULL DEFAULT 0,
    payload_json TEXT NOT NULL DEFAULT '{}',
    error_message TEXT,
    scheduled_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS applications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    stage TEXT NOT NULL DEFAULT 'draft', -- draft | ready_for_review | confirmed_sent | interviewing | offer | rejected | withdrawn
    cv_draft TEXT NOT NULL DEFAULT '',
    cover_letter_draft TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    confirmation_required INTEGER NOT NULL DEFAULT 1,
    confirmed_by_user INTEGER NOT NULL DEFAULT 0,
    confirmation_receipt TEXT,
    confirmed_at TEXT,
    submitted_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS interviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id INTEGER NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
    scheduled_for TEXT NOT NULL,
    interview_type TEXT NOT NULL DEFAULT 'screening', -- screening | technical | behavioral | final
    location_or_link TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'scheduled', -- scheduled | completed | cancelled
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL,
    entity_id INTEGER,
    event_type TEXT NOT NULL,
    message TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
