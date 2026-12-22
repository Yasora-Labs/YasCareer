-- 002_settings_and_tracking.sql: Persistent settings and application response/follow-up tracking

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

ALTER TABLE applications ADD COLUMN follow_up_date TEXT;
ALTER TABLE applications ADD COLUMN response_notes TEXT NOT NULL DEFAULT '';
