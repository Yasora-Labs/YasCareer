"""FastAPI application for YasCareer (localhost-only by default)."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from yascareer import __version__
from yascareer.adapters import BlockedSourceError, fetch_source_jobs
from yascareer.cv_parser import extract_text_from_pdf, parse_cv_text
from yascareer.db import connect, redact_sensitive, run_migrations, seed_defaults, utc_now
from yascareer.models import ProfileUpdate, SearchProfileCreate, SourceCreate
from yascareer.repository import (
    get_dashboard_stats,
    get_profile,
    list_search_profiles,
    list_sources,
    record_event,
    search_jobs,
    update_profile,
    upsert_jobs,
)
from yascareer.worker import QueueWorker

STATIC_DIR = Path(__file__).parent / "static"


def create_app(db_path: str | Path | None = None) -> FastAPI:
    """Create and configure the YasCareer FastAPI app."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        conn = connect(db_path)
        run_migrations(conn)
        seed_defaults(conn)
        worker = QueueWorker(conn)
        worker.recover_crashed_jobs()
        app.state.db = conn
        app.state.worker = worker
        try:
            yield
        finally:
            await worker.stop_background_loop()
            conn.close()

    app = FastAPI(
        title="YasCareer",
        version=__version__,
        description="Local-first job discovery, matching, and application workspace.",
        lifespan=lifespan,
    )

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "version": __version__, "bind": "127.0.0.1"}

    @app.get("/api/stats")
    def stats() -> dict[str, int]:
        return get_dashboard_stats(app.state.db)

    @app.get("/api/profile")
    def api_get_profile() -> dict[str, Any]:
        return get_profile(app.state.db)

    @app.put("/api/profile")
    def api_update_profile(payload: ProfileUpdate) -> dict[str, Any]:
        return update_profile(app.state.db, payload.model_dump())

    @app.post("/api/profile/import-cv")
    async def api_import_cv(
        file: UploadFile | None = File(default=None),
        text: str | None = Form(default=None),
    ) -> dict[str, Any]:
        raw_text = ""
        if file is not None:
            content = await file.read()
            filename = (file.filename or "").lower()
            if filename.endswith(".pdf") or content[:4] == b"%PDF":
                raw_text = extract_text_from_pdf(content)
            else:
                raw_text = content.decode("utf-8", errors="replace")
        elif text is not None:
            raw_text = text

        if not raw_text.strip():
            raise HTTPException(status_code=400, detail="CV file or text is empty.")

        parsed = parse_cv_text(raw_text)
        updated = update_profile(
            app.state.db,
            {
                "skills": parsed.skills,
                "languages": parsed.languages or ["en"],
                "target_roles": parsed.target_roles,
                "seniority": parsed.seniority,
                "headline": parsed.headline,
            },
            raw_cv_text=parsed.raw_text,
        )
        return {"profile": updated, "extracted": {"skills_count": len(parsed.skills)}}

    @app.get("/api/search-profiles")
    def api_list_search_profiles() -> list[dict[str, Any]]:
        return list_search_profiles(app.state.db)

    @app.post("/api/search-profiles")
    def api_create_search_profile(payload: SearchProfileCreate) -> dict[str, Any]:
        conn = app.state.db
        now = utc_now()
        weights = payload.weights or {
            "skills": 0.4,
            "role": 0.2,
            "work_model": 0.15,
            "language": 0.1,
            "location": 0.1,
            "salary": 0.05,
        }
        with conn:
            cur = conn.execute(
                """
                INSERT INTO search_profiles (
                    name, preset_key, query, country, remote_only, no_travel,
                    languages_json, min_salary, weights_json, active, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (
                    payload.name,
                    payload.preset_key,
                    payload.query,
                    payload.country,
                    1 if payload.remote_only else 0,
                    1 if payload.no_travel else 0,
                    json.dumps(payload.languages),
                    payload.min_salary,
                    json.dumps(weights),
                    now,
                    now,
                ),
            )
        return {"id": cur.lastrowid, "name": payload.name}

    @app.get("/api/sources")
    def api_list_sources() -> list[dict[str, Any]]:
        return list_sources(app.state.db)

    @app.post("/api/sources")
    def api_create_source(payload: SourceCreate) -> dict[str, Any]:
        conn = app.state.db
        now = utc_now()
        with conn:
            cur = conn.execute(
                """
                INSERT INTO sources (
                    name, adapter_type, config_json, rate_limit_seconds,
                    enabled, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    payload.name,
                    payload.adapter_type,
                    json.dumps(payload.config),
                    max(0.5, payload.rate_limit_seconds),
                    1 if payload.enabled else 0,
                    now,
                    now,
                ),
            )
        return {"id": cur.lastrowid, "name": payload.name}

    @app.post("/api/sources/{source_id}/sync")
    async def api_sync_source(
        source_id: int, limit: int = Query(default=25, ge=1, le=100)
    ) -> dict[str, Any]:
        conn = app.state.db
        row = conn.execute("SELECT * FROM sources WHERE id = ?", (source_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Source not found")

        config = json.loads(row["config_json"] or "{}")
        now = utc_now()
        try:
            normalized = await fetch_source_jobs(
                row["adapter_type"],
                config,
                rate_limit_seconds=float(row["rate_limit_seconds"]),
                limit=limit,
            )
            counts = upsert_jobs(conn, source_id, normalized)
            app.state.worker._score_all_active()
            with conn:
                conn.execute(
                    "UPDATE sources SET last_run_at = ?, last_status = 'ok', "
                    "last_error = NULL, updated_at = ? WHERE id = ?",
                    (now, now, source_id),
                )
                record_event(
                    conn,
                    "source",
                    source_id,
                    "source_synced",
                    f"Synced {len(normalized)} jobs from {row['name']}",
                    counts,
                )
            return {"source_id": source_id, "fetched": len(normalized), **counts}
        except BlockedSourceError as exc:
            err = redact_sensitive(str(exc))
            with conn:
                conn.execute(
                    "UPDATE sources SET last_run_at = ?, last_status = 'blocked', "
                    "last_error = ?, updated_at = ? WHERE id = ?",
                    (now, err, now, source_id),
                )
            raise HTTPException(status_code=403, detail=err) from exc
        except Exception as exc:
            err = redact_sensitive(str(exc))
            with conn:
                conn.execute(
                    "UPDATE sources SET last_run_at = ?, last_status = 'error', "
                    "last_error = ?, updated_at = ? WHERE id = ?",
                    (now, err, now, source_id),
                )
            raise HTTPException(status_code=502, detail=err) from exc

    @app.get("/api/jobs")
    def api_list_jobs(
        query: str = "",
        work_model: str = "",
        country: str = "",
        status: str = "active",
        include_duplicates: bool = False,
        saved_only: bool = False,
        shortlisted_only: bool = False,
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> list[dict[str, Any]]:
        return search_jobs(
            app.state.db,
            query=query,
            work_model=work_model,
            country=country,
            status=status,
            include_duplicates=include_duplicates,
            saved_only=saved_only,
            shortlisted_only=shortlisted_only,
            limit=limit,
            offset=offset,
        )

    @app.post("/api/jobs/{job_id}/save")
    def api_toggle_save(job_id: int, saved: bool = True) -> dict[str, Any]:
        conn = app.state.db
        with conn:
            cur = conn.execute(
                "UPDATE jobs SET saved = ? WHERE id = ?", (1 if saved else 0, job_id)
            )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Job not found")
        return {"id": job_id, "saved": saved}

    @app.post("/api/jobs/{job_id}/shortlist")
    def api_toggle_shortlist(job_id: int, shortlisted: bool = True) -> dict[str, Any]:
        conn = app.state.db
        with conn:
            cur = conn.execute(
                "UPDATE jobs SET shortlisted = ? WHERE id = ?",
                (1 if shortlisted else 0, job_id),
            )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Job not found")
        return {"id": job_id, "shortlisted": shortlisted}

    @app.post("/api/jobs/score")
    def api_score_jobs() -> dict[str, int]:
        scored = app.state.worker._score_all_active()
        return {"scored": scored}

    @app.get("/api/queue")
    def api_list_queue() -> list[dict[str, Any]]:
        rows = app.state.db.execute(
            "SELECT * FROM queue_jobs ORDER BY id DESC LIMIT 50"
        ).fetchall()
        return [
            {
                "id": r["id"],
                "source_id": r["source_id"],
                "job_type": r["job_type"],
                "status": r["status"],
                "attempts": r["attempts"],
                "max_attempts": r["max_attempts"],
                "progress_current": r["progress_current"],
                "progress_total": r["progress_total"],
                "error_message": r["error_message"],
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]

    @app.post("/api/queue/enqueue")
    async def api_enqueue(
        job_type: str = Query(default="fetch_source"),
        source_id: int | None = Query(default=None),
        run_now: bool = Query(default=False),
    ) -> dict[str, Any]:
        qid = app.state.worker.enqueue(job_type, source_id=source_id)
        if run_now:
            await app.state.worker.run_pending_once()
        return {"queue_id": qid}

    @app.post("/api/queue/{queue_id}/pause")
    def api_pause_queue(queue_id: int) -> dict[str, Any]:
        ok = app.state.worker.pause(queue_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Queue job not pauseable")
        return {"id": queue_id, "status": "paused"}

    @app.post("/api/queue/{queue_id}/resume")
    def api_resume_queue(queue_id: int) -> dict[str, Any]:
        ok = app.state.worker.resume(queue_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Queue job not paused")
        return {"id": queue_id, "status": "pending"}

    @app.post("/api/queue/{queue_id}/cancel")
    def api_cancel_queue(queue_id: int) -> dict[str, Any]:
        ok = app.state.worker.cancel(queue_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Queue job not cancellable")
        return {"id": queue_id, "status": "cancelled"}

    return app


app = create_app()
