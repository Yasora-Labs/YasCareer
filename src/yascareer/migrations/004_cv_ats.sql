-- 004_cv_ats.sql: Structured editable canonical CV sections and per-job tailored CV revisions

ALTER TABLE profiles ADD COLUMN cv_sections_json TEXT NOT NULL DEFAULT '{}';
ALTER TABLE profiles ADD COLUMN cv_layout_meta_json TEXT NOT NULL DEFAULT '{}';

CREATE TABLE IF NOT EXISTS cv_revisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    job_id INTEGER REFERENCES jobs(id) ON DELETE CASCADE,
    application_id INTEGER REFERENCES applications(id) ON DELETE SET NULL,
    title TEXT NOT NULL DEFAULT '',
    tailored_text TEXT NOT NULL DEFAULT '',
    sections_json TEXT NOT NULL DEFAULT '{}',
    ats_audit_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_cv_revisions_job ON cv_revisions(job_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_cv_revisions_profile ON cv_revisions(profile_id, updated_at DESC);
