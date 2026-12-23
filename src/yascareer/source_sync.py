"""One shared sync flow for a configured source (API route and queue worker)."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

import httpx

from yascareer.adapters import (
    COMPLETE_LISTING_ADAPTERS,
    BlockedSourceError,
    RateLimitedError,
    fetch_source_jobs,
)
from yascareer.db import redact_sensitive, utc_now
from yascareer.repository import (
    expire_missing_jobs,
    expire_stale_jobs,
    record_event,
    touch_source_jobs,
    upsert_jobs,
)


def failure_status(exc: Exception) -> str:
    if isinstance(exc, BlockedSourceError):
        return "blocked"
    if isinstance(exc, RateLimitedError):
        return "rate_limited"
    return "error"


def mark_source_failure(conn: sqlite3.Connection, source_id: int, exc: Exception) -> str:
    """Persist a clean, redacted error on the source and return the message."""
    message = redact_sensitive(str(exc))
    now = utc_now()
    with conn:
        conn.execute(
            "UPDATE sources SET last_run_at = ?, last_status = ?, last_error = ?, "
            "updated_at = ? WHERE id = ?",
            (now, failure_status(exc), message, now, source_id),
        )
    return message


async def sync_source(
    conn: sqlite3.Connection,
    source: sqlite3.Row,
    *,
    limit: int = 25,
    client: httpx.AsyncClient | None = None,
    page_adapter: Any | None = None,
) -> dict[str, Any]:
    """Fetch a source, upsert jobs (dedupe/canonical preference) and age out dead ones."""
    source_id = int(source["id"])
    config = json.loads(source["config_json"] or "{}")
    has_jobs = conn.execute(
        "SELECT 1 FROM jobs WHERE source_id = ? AND posting_status = 'active' LIMIT 1",
        (source_id,),
    ).fetchone()
    # Validators are only trusted while we still hold the jobs they described.
    conditional: dict[str, Any] = {
        "etag": source["http_etag"] if has_jobs else None,
        "last_modified": source["http_last_modified"] if has_jobs else None,
    }
    jobs = await fetch_source_jobs(
        source["adapter_type"],
        config,
        rate_limit_seconds=float(source["rate_limit_seconds"]),
        limit=limit,
        client=client,
        conditional=conditional,
        page_adapter=page_adapter,
    )

    expired_missing = 0
    if conditional.get("not_modified"):
        counts = {"inserted": 0, "updated": 0, "duplicates": 0}
        touch_source_jobs(conn, source_id)
    else:
        counts = upsert_jobs(conn, source_id, jobs)
        # A direct-ATS listing is complete when it was not cut off by `limit`; an empty
        # answer is never trusted as "everything was withdrawn".
        if source["adapter_type"] in COMPLETE_LISTING_ADAPTERS and jobs and len(jobs) < limit:
            expired_missing = expire_missing_jobs(conn, source_id, {j.canonical_url for j in jobs})
    aged = expire_stale_jobs(conn)

    now = utc_now()
    with conn:
        conn.execute(
            "UPDATE sources SET last_run_at = ?, last_status = 'ok', last_error = NULL, "
            "http_etag = COALESCE(?, http_etag), "
            "http_last_modified = COALESCE(?, http_last_modified), updated_at = ? WHERE id = ?",
            (now, conditional.get("etag"), conditional.get("last_modified"), now, source_id),
        )
        record_event(
            conn,
            "source",
            source_id,
            "source_synced",
            f"Synced {len(jobs)} jobs from {source['name']}",
            {**counts, "expired": expired_missing + aged["expired"]},
        )
    return {
        "source_id": source_id,
        "fetched": len(jobs),
        **counts,
        "expired": expired_missing + aged["expired"],
        "not_modified": bool(conditional.get("not_modified")),
    }
