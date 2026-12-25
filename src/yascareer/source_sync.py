"""One shared sync flow for a configured source (API route and queue worker)."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from typing import Any
from urllib.parse import quote_plus

import httpx

from yascareer.adapters import (
    COMPLETE_LISTING_ADAPTERS,
    BlockedSourceError,
    NormalizedJob,
    RateLimitedError,
    fetch_source_jobs,
    normalize_country,
)
from yascareer.db import redact_sensitive, utc_now
from yascareer.repository import (
    expire_missing_jobs,
    expire_stale_jobs,
    record_event,
    touch_source_jobs,
    upsert_jobs,
)

_VALID_WORK_MODELS = frozenset({"", "remote", "hybrid", "onsite"})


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


def _matches_live_filter(
    job: NormalizedJob,
    *,
    query: str,
    country: str,
    work_model: str,
) -> bool:
    if work_model and job.work_model != work_model:
        return False
    if country and job.country.upper() not in (country, "GLOBAL"):
        return False
    if query:
        haystack = " ".join(
            [
                job.title,
                job.company,
                job.location,
                job.description,
                " ".join(job.requirements),
            ]
        ).lower()
        terms = [t for t in query.lower().split() if t]
        if not all(term in haystack for term in terms[:8]):
            return False
    return True


def _get_or_create_live_source(
    conn: sqlite3.Connection,
    *,
    adapter_type: str,
    display_name: str,
    rate_limit_seconds: float,
) -> int:
    source_name = f"Live search: {display_name}"
    row = conn.execute(
        "SELECT id FROM sources WHERE adapter_type = ? AND name = ? LIMIT 1",
        (adapter_type, source_name),
    ).fetchone()
    if row is not None:
        return int(row["id"])
    now = utc_now()
    with conn:
        cur = conn.execute(
            """
            INSERT INTO sources (
                name, adapter_type, config_json, rate_limit_seconds,
                enabled, created_at, updated_at
            ) VALUES (?, ?, '{}', ?, 0, ?, ?)
            """,
            (source_name, adapter_type, rate_limit_seconds, now, now),
        )
    return int(cur.lastrowid)


async def live_search_jobs(
    conn: sqlite3.Connection,
    *,
    query: str = "",
    country: str = "",
    work_model: str = "",
    limit: int = 25,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Query authorized no-key public job sources live, persist/dedupe matches, report status."""
    q = (query or "").strip()
    norm_country = normalize_country(country)
    wm = (work_model or "").strip().lower()
    if wm not in _VALID_WORK_MODELS:
        raise ValueError(f"Unsupported work_model: {work_model}")
    if not q and not norm_country:
        raise ValueError("Enter a search query or country before searching live.")
    bounded_limit = max(1, min(int(limit), 100))

    targets: list[dict[str, Any]] = []
    if norm_country == "DE" or (not norm_country and q):
        ba_cfg: dict[str, Any] = {}
        if q:
            ba_cfg["was"] = q
        if wm == "remote":
            ba_cfg["homeoffice"] = True
        targets.append(
            {
                "adapter": "bundesagentur",
                "name": "Bundesagentur für Arbeit",
                "config": ba_cfg,
                "rate_limit": 3.0,
                "fetch_limit": bounded_limit,
                "filter_query": False,
            }
        )

    targets.append(
        {
            "adapter": "arbeitnow",
            "name": "Arbeitnow",
            "config": {"url": "https://www.arbeitnow.com/api/job-board-api"},
            "rate_limit": 2.0,
            "fetch_limit": max(bounded_limit, 100),
            "filter_query": True,
        }
    )

    remotive_url = (
        f"https://remotive.com/api/remote-jobs?search={quote_plus(q)}"
        if q
        else "https://remotive.com/api/remote-jobs"
    )
    targets.append(
        {
            "adapter": "remotive",
            "name": "Remotive",
            "config": {"url": remotive_url},
            "rate_limit": 2.0,
            "fetch_limit": max(bounded_limit, 50),
            "filter_query": True,
        }
    )

    raw_results = await asyncio.gather(
        *[
            fetch_source_jobs(
                t["adapter"],
                t["config"],
                rate_limit_seconds=t["rate_limit"],
                limit=t["fetch_limit"],
                client=client,
            )
            for t in targets
        ],
        return_exceptions=True,
    )

    source_results: list[dict[str, Any]] = []
    errors: list[str] = []
    matched_urls: list[str] = []
    total_fetched = 0
    total_matched = 0
    total_added = 0
    total_updated = 0
    total_duplicates = 0

    for target, outcome in zip(targets, raw_results, strict=True):
        source_id = _get_or_create_live_source(
            conn,
            adapter_type=target["adapter"],
            display_name=target["name"],
            rate_limit_seconds=target["rate_limit"],
        )
        if isinstance(outcome, BaseException):
            if not isinstance(outcome, Exception):
                raise outcome
            msg = mark_source_failure(conn, source_id, outcome)
            status = failure_status(outcome)
            source_results.append(
                {
                    "adapter": target["adapter"],
                    "name": target["name"],
                    "source_id": source_id,
                    "status": status,
                    "fetched": 0,
                    "matched": 0,
                    "added": 0,
                    "updated": 0,
                    "duplicates": 0,
                    "error": msg,
                }
            )
            errors.append(f"{target['name']}: {msg}")
            continue

        fetched_jobs = outcome
        matched = [
            job
            for job in fetched_jobs
            if _matches_live_filter(
                job,
                query=q if target["filter_query"] else "",
                country=norm_country,
                work_model=wm,
            )
        ][:bounded_limit]
        counts = upsert_jobs(conn, source_id, matched) if matched else {
            "inserted": 0,
            "updated": 0,
            "duplicates": 0,
        }
        now = utc_now()
        with conn:
            conn.execute(
                "UPDATE sources SET last_run_at = ?, last_status = 'ok', last_error = NULL, "
                "updated_at = ? WHERE id = ?",
                (now, now, source_id),
            )
            record_event(
                conn,
                "source",
                source_id,
                "source_live_searched",
                f"Live searched {target['name']}: {len(matched)}/{len(fetched_jobs)} matched",
                {
                    "query": q,
                    "country": norm_country,
                    "fetched": len(fetched_jobs),
                    "matched": len(matched),
                    **counts,
                },
            )
        if not target["filter_query"]:
            matched_urls.extend(j.canonical_url for j in matched)
        total_fetched += len(fetched_jobs)
        total_matched += len(matched)
        total_added += counts["inserted"]
        total_updated += counts["updated"]
        total_duplicates += counts["duplicates"]
        source_results.append(
            {
                "adapter": target["adapter"],
                "name": target["name"],
                "source_id": source_id,
                "status": "ok",
                "fetched": len(fetched_jobs),
                "matched": len(matched),
                "added": counts["inserted"],
                "updated": counts["updated"],
                "duplicates": counts["duplicates"],
                "error": None,
            }
        )

    return {
        "query": q,
        "country": norm_country,
        "work_model": wm,
        "fetched": total_fetched,
        "matched": total_matched,
        "added": total_added,
        "updated": total_updated,
        "duplicates": total_duplicates,
        "sources": source_results,
        "errors": errors,
        "server_matched_urls": matched_urls,
    }
