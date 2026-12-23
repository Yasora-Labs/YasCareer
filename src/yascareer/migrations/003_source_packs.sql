-- Source packs: canonical-record priority for cross-source dedupe, HTTP validators for
-- conditional requests (ETag / If-Modified-Since).
ALTER TABLE jobs ADD COLUMN source_priority INTEGER NOT NULL DEFAULT 1; -- 2 = direct company ATS
UPDATE jobs SET source_priority = 2
    WHERE source_id IN (SELECT id FROM sources WHERE adapter_type IN ('greenhouse'));
ALTER TABLE sources ADD COLUMN http_etag TEXT;
ALTER TABLE sources ADD COLUMN http_last_modified TEXT;
CREATE INDEX IF NOT EXISTS idx_jobs_source ON jobs(source_id, posting_status);
