"""FastAPI application for YasCareer (localhost-only by default)."""

from __future__ import annotations

import json
import os
import tempfile
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    Response,
)
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask

from yascareer import __version__, ai, inbox, rating, updater
from yascareer.adapters import (
    BlockedSourceError,
    RateLimitedError,
    resolve_source_url,
    validate_source_connection,
)
from yascareer.analytics import build_analytics
from yascareer.applications import (
    ConfirmationRequiredError,
    create_application,
    export_application_markdown,
    get_application,
    import_manual_email,
    list_applications,
    prepare_application_pack,
    submit_application_with_confirmation,
    update_application,
)
from yascareer.ats_detect import DetectionError, detect_ats_source
from yascareer.ats_optimizer import audit_cv_for_job
from yascareer.auto_apply import (
    confirm_auto_apply_run,
    get_auto_apply_config,
    get_auto_apply_run,
    list_auto_apply_runs,
    preview_auto_apply,
    run_auto_apply,
    update_auto_apply_config,
)
from yascareer.autopilot import (
    build_daily_digest,
    get_autopilot_config,
    list_autopilot_runs,
    run_autopilot_cycle,
    update_autopilot_config,
)
from yascareer.backup import (
    create_sqlite_backup_file,
    export_applications_csv,
    export_applications_json,
    export_backup_json,
    export_jobs_csv,
    export_jobs_json,
    get_settings,
    restore_backup_json,
    update_settings,
)
from yascareer.browser_adapter import get_browser_engine_status
from yascareer.cv_export import (
    build_tailored_cv,
    render_ats_docx,
    render_ats_markdown,
    render_ats_pdf,
)
from yascareer.cv_parser import (
    DocxLimitError,
    PdfLimitError,
    extract_text_from_docx,
    extract_text_from_pdf,
    inspect_docx_layout,
    parse_cv_sections,
    parse_cv_text,
)
from yascareer.cv_studio import (
    MAX_PHOTO_BYTES,
    delete_cv_photo,
    get_cv_design,
    get_cv_studio_metadata,
    render_visual_cover_letter_html,
    render_visual_cv_html,
    save_cv_photo_bytes,
    update_cv_design,
)
from yascareer.db import (
    connect,
    get_db_path,
    redact_sensitive,
    run_migrations,
    seed_defaults,
    utc_now,
)
from yascareer.demo import load_synthetic_demo_into_conn
from yascareer.feedback import dismiss_job, list_blocked_companies, unblock_company
from yascareer.interview_prep import (
    get_interview_prep,
    list_interview_preps,
    prepare_and_save_interview_prep,
    verify_grounding_diff,
)
from yascareer.job_alerts import parse_job_alert
from yascareer.models import (
    ApplicationCreate,
    ApplicationSubmitRequest,
    ApplicationUpdate,
    AutoApplyConfigUpdate,
    AutoApplyConfirmRequest,
    AutoApplyRunRequest,
    AutopilotConfigUpdate,
    CountryPackApply,
    CVDesignUpdate,
    CVRevisionUpdate,
    CVSectionsUpdate,
    CVTailorRequest,
    DismissJobRequest,
    EmailImportRequest,
    InterviewCreate,
    InterviewPrepRequest,
    InterviewUpdate,
    JobAlertImportRequest,
    LiveSearchRequest,
    PreparePackRequest,
    PresetToggle,
    ProfileUpdate,
    RatingIn,
    RatingPrompted,
    SearchProfileCreate,
    SettingsUpdate,
    SourceCreate,
    SourceDetect,
    SourceUpdate,
    UpdatePrefs,
    UpdateSkip,
    UpdateToken,
)
from yascareer.notifications import (
    create_notification,
    list_notifications,
    mark_all_notifications_read,
    mark_notification_read,
)
from yascareer.presets import (
    apply_country_defaults,
    apply_profile_source_defaults,
    list_packs,
    set_presets_enabled,
)
from yascareer.reminders import build_reminders
from yascareer.repository import (
    _row_to_job,
    delete_cv_revision,
    get_cv_revision,
    get_dashboard_stats,
    get_or_create_alert_source,
    get_profile,
    list_cv_revisions,
    list_search_profiles,
    list_sources,
    record_event,
    save_cv_revision,
    search_jobs,
    update_cv_revision,
    update_profile,
    upsert_jobs,
)
from yascareer.source_sync import live_search_jobs, mark_source_failure, sync_source
from yascareer.worker import QueueWorker

STATIC_DIR = Path(__file__).parent / "static"
MAX_BODY_BYTES = 50 * 1024 * 1024  # JSON restore ceiling
MAX_CV_BYTES = 10 * 1024 * 1024
MAX_PDF_PAGES = 100
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
_DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _allowed_hosts() -> set[str]:
    extra = os.environ.get("YASCAREER_ALLOWED_HOSTS", "")
    base = {"127.0.0.1", "localhost", "[::1]"}
    if os.environ.get("YASCAREER_TESTING") == "1":
        base.add("testserver")
    return base | {h.strip().lower() for h in extra.split(",") if h.strip()}


def _hostname(netloc: str) -> str:
    netloc = netloc.strip().lower()
    if netloc.startswith("["):
        if "]" not in netloc:
            return ""
        return netloc.split("]", 1)[0] + "]"
    return netloc.split(":", 1)[0]


def _apply_security_headers(request: Request, response):
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "img-src 'self' data:; connect-src 'self'; font-src 'self'; "
        "object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'",
    )
    return response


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
        app.state.db_path = get_db_path(db_path)
        app.state.worker = worker
        # test seams: an injected httpx client / page adapter replaces the real network
        app.state.source_http_client = None
        app.state.page_adapter = None
        app.state.pending_update = updater.finish_pending_update(conn)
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

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        allowed = _allowed_hosts()
        host = request.headers.get("host", "")
        if _hostname(host) not in allowed:
            return _apply_security_headers(
                request, JSONResponse({"detail": "Host not allowed"}, status_code=403)
            )
        if request.method not in _SAFE_METHODS:
            origin = request.headers.get("origin")
            if origin is not None:
                parsed_origin = urlparse(origin)
                if (
                    parsed_origin.scheme not in ("http", "https")
                    or not parsed_origin.netloc
                    or parsed_origin.netloc.lower() != host.lower()
                    or _hostname(parsed_origin.netloc) not in allowed
                ):
                    return _apply_security_headers(
                        request,
                        JSONResponse({"detail": "Cross-origin request blocked"}, status_code=403),
                    )
            if request.headers.get("sec-fetch-site", "same-origin") == "cross-site":
                return _apply_security_headers(
                    request,
                    JSONResponse({"detail": "Cross-origin request blocked"}, status_code=403),
                )
            length = request.headers.get("content-length")
            if length and length.isdigit() and int(length) > MAX_BODY_BYTES:
                return _apply_security_headers(
                    request, JSONResponse({"detail": "Payload too large"}, status_code=413)
                )
        response = await call_next(request)
        return _apply_security_headers(request, response)

    def _get_job_or_404(job_id: int) -> dict[str, Any]:
        row = app.state.db.execute(
            """
            SELECT j.*, s.name AS source_name
            FROM jobs j
            LEFT JOIN sources s ON s.id = j.source_id
            WHERE j.id = ?
            """,
            (job_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Job not found")
        return _row_to_job(row)

    def _profile_export_sections() -> dict[str, Any]:
        profile = get_profile(app.state.db)
        sections = dict(
            profile.get("cv_sections")
            or (parse_cv_sections(profile["raw_cv_text"]) if profile.get("raw_cv_text") else {})
        )
        sections.setdefault("display_name", profile.get("display_name") or "Candidate")
        if profile.get("headline") and not sections.get("headline"):
            sections["headline"] = profile["headline"]
        if profile.get("skills") and not sections.get("skills"):
            sections["skills"] = profile["skills"]
        if profile.get("languages") and not sections.get("languages"):
            sections["languages"] = profile["languages"]
        return sections

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/manifest.webmanifest", include_in_schema=False)
    def webmanifest() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "manifest.webmanifest",
            media_type="application/manifest+json",
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/sw.js", include_in_schema=False)
    def service_worker() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "sw.js",
            media_type="application/javascript",
            headers={
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Service-Worker-Allowed": "/",
            },
        )

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "version": __version__, "bind": "127.0.0.1"}

    @app.get("/api/stats")
    def stats() -> dict[str, int]:
        return get_dashboard_stats(app.state.db)

    @app.get("/api/analytics")
    def api_analytics() -> dict[str, Any]:
        return build_analytics(app.state.db)

    @app.get("/api/settings")
    def api_get_settings() -> dict[str, Any]:
        return get_settings(app.state.db)

    @app.put("/api/settings")
    def api_update_settings(payload: SettingsUpdate) -> dict[str, Any]:
        try:
            return update_settings(app.state.db, payload.model_dump())
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    def _update_call(fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (updater.UpdateError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/update/status")
    def api_update_status() -> dict[str, Any]:
        return {
            "current": __version__,
            "repo": updater.UPDATE_REPO,
            "has_token": updater.get_token(app.state.db_path) is not None,
            "pending": app.state.pending_update,
            **updater.get_prefs(app.state.db),
        }

    @app.post("/api/update/check")
    def api_update_check(manual: bool = False) -> dict[str, Any]:
        return updater.check_for_updates(app.state.db, app.state.db_path, manual=manual)

    @app.put("/api/update/prefs")
    def api_update_prefs(payload: UpdatePrefs) -> dict[str, bool]:
        return updater.set_prefs(app.state.db, payload.model_dump())

    @app.put("/api/update/token")
    def api_update_token(payload: UpdateToken) -> dict[str, bool]:
        _update_call(updater.set_token, app.state.db_path, payload.token)
        return {"has_token": bool(payload.token)}

    @app.post("/api/update/skip")
    def api_update_skip(payload: UpdateSkip) -> dict[str, str]:
        _update_call(updater.skip_version, app.state.db, payload.version)
        return {"skipped": payload.version}

    @app.post("/api/update/apply")
    def api_update_apply() -> dict[str, Any]:
        return _update_call(updater.apply_update, app.state.db, app.state.db_path)

    @app.post("/api/update/rollback")
    def api_update_rollback() -> dict[str, Any]:
        result = _update_call(updater.rollback_data, app.state.db, app.state.db_path)
        app.state.pending_update = None
        return result

    @app.get("/api/rating")
    def api_rating_get() -> dict[str, Any]:
        return rating.get_rating(app.state.db)

    @app.put("/api/rating")
    def api_rating_put(payload: RatingIn) -> dict[str, Any]:
        return rating.set_rating(app.state.db, payload.stars)

    @app.post("/api/rating/prompted")
    def api_rating_prompted(payload: RatingPrompted) -> dict[str, Any]:
        return rating.mark_prompted(app.state.db, payload.never)

    def _inbox_call(fn, *args):
        try:
            return fn(app.state.db_path, *args)
        except inbox.InboxError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/inbox")
    def api_inbox() -> list[dict[str, Any]]:
        return inbox.list_pending(app.state.db_path)

    @app.get("/api/inbox/{file_id}/content")
    def api_inbox_content(file_id: str) -> FileResponse:
        path, _, _ = _inbox_call(inbox.resolve, file_id)
        return FileResponse(path, media_type="application/octet-stream", filename=path.name)

    @app.delete("/api/inbox/{file_id}")
    def api_inbox_dismiss(file_id: str) -> dict[str, bool]:
        _inbox_call(inbox.dismiss, file_id)
        return {"dismissed": True}

    @app.get("/api/browser-engine")
    def api_browser_engine() -> dict[str, Any]:
        settings = get_settings(app.state.db)
        return get_browser_engine_status(str(settings.get("browser_engine", "auto")))

    @app.post("/api/demo/load")
    def api_load_demo(overwrite_profile: bool = Query(default=False)) -> dict[str, int]:
        return load_synthetic_demo_into_conn(app.state.db, overwrite_profile=overwrite_profile)

    @app.get("/api/backup/json")
    def api_backup_json() -> JSONResponse:
        data = export_backup_json(app.state.db)
        return JSONResponse(
            content=data,
            headers={"Content-Disposition": 'attachment; filename="yascareer-backup.json"'},
        )

    @app.get("/api/backup/sqlite")
    def api_backup_sqlite() -> FileResponse:
        fd, tmp_name = tempfile.mkstemp(prefix="yascareer-backup-", suffix=".db")
        os.close(fd)
        tmp_path = Path(tmp_name)
        create_sqlite_backup_file(app.state.db, tmp_path)
        return FileResponse(
            path=tmp_path,
            media_type="application/x-sqlite3",
            filename="yascareer-backup.db",
            background=BackgroundTask(lambda p=tmp_path: p.unlink(missing_ok=True)),
        )

    @app.post("/api/restore/json")
    async def api_restore_json(
        request: Request, dry_run: bool = Query(default=False)
    ) -> dict[str, Any]:
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > MAX_BODY_BYTES:
                raise HTTPException(status_code=413, detail="Payload too large")
        try:
            payload = json.loads(bytes(body))
        except (ValueError, UnicodeDecodeError) as exc:
            raise HTTPException(status_code=400, detail="Invalid JSON backup payload") from exc
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="Backup payload must be a JSON object")
        tables = ("profiles", "sources", "jobs", "applications", "interviews", "events")
        conn = app.state.db
        if dry_run:
            incoming = {t: len(payload.get(t) or []) for t in tables}
            current = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}
            return {"dry_run": True, "backup": incoming, "current": current}
        try:
            safety = Path(app.state.db_path).parent / (
                f"pre-restore-{utc_now().replace(':', '-')}-{uuid.uuid4().hex[:6]}.json"
            )
            fd = os.open(
                safety,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
                0o600,
            )
            with os.fdopen(fd, "w") as fh:
                json.dump(export_backup_json(conn), fh)
            counts = restore_backup_json(conn, payload)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {**counts, "pre_restore_backup": str(safety)}

    @app.get("/api/history")
    def api_history(
        application_id: int | None = Query(default=None), limit: int = Query(default=100, le=500)
    ) -> list[dict[str, Any]]:
        sql = "SELECT id, entity_type, entity_id, event_type, message, created_at FROM events"
        params: list[Any] = []
        if application_id is not None:
            sql += " WHERE entity_type = 'application' AND entity_id = ?"
            params.append(application_id)
        sql += " ORDER BY created_at DESC, id DESC LIMIT ?"
        params.append(limit)
        return [dict(r) for r in app.state.db.execute(sql, params).fetchall()]

    @app.get("/api/reminders")
    def api_reminders(days: int = Query(default=14, ge=1, le=365)) -> list[dict[str, Any]]:
        return build_reminders(app.state.db, days)

    @app.get("/api/notifications")
    def api_list_notifications(
        unread_only: bool = Query(default=False),
        limit: int = Query(default=50, ge=1, le=200),
    ) -> dict[str, Any]:
        return list_notifications(app.state.db, unread_only=unread_only, limit=limit)

    @app.post("/api/notifications/{notification_id}/read")
    def api_mark_notification_read(notification_id: int) -> dict[str, Any]:
        try:
            return mark_notification_read(app.state.db, notification_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/notifications/read-all")
    def api_mark_all_notifications_read() -> dict[str, int]:
        return mark_all_notifications_read(app.state.db)

    @app.get("/api/export/jobs.csv", response_class=PlainTextResponse)
    def api_export_jobs_csv() -> PlainTextResponse:
        csv_text = export_jobs_csv(app.state.db)
        return PlainTextResponse(
            content=csv_text,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="yascareer-jobs.csv"'},
        )

    @app.get("/api/export/jobs.json")
    def api_export_jobs_json() -> JSONResponse:
        return JSONResponse(
            content=export_jobs_json(app.state.db),
            headers={"Content-Disposition": 'attachment; filename="yascareer-jobs.json"'},
        )

    @app.get("/api/export/applications.csv", response_class=PlainTextResponse)
    def api_export_applications_csv() -> PlainTextResponse:
        csv_text = export_applications_csv(app.state.db)
        return PlainTextResponse(
            content=csv_text,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="yascareer-applications.csv"'},
        )

    @app.get("/api/export/applications.json")
    def api_export_applications_json() -> JSONResponse:
        return JSONResponse(
            content=export_applications_json(app.state.db),
            headers={"Content-Disposition": 'attachment; filename="yascareer-applications.json"'},
        )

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
        layout_meta: dict[str, Any] = {
            "source_format": "text",
            "table_count": 0,
            "drawing_count": 0,
            "textbox_count": 0,
            "column_count": 1,
        }
        if file is not None:
            content = await file.read(MAX_CV_BYTES + 1)
            if len(content) > MAX_CV_BYTES:
                raise HTTPException(status_code=413, detail="CV file too large (max 10 MB)")
            filename = (file.filename or "").lower()
            if filename.endswith(".pdf") or content[:4] == b"%PDF":
                try:
                    raw_text = extract_text_from_pdf(content, max_pages=MAX_PDF_PAGES)
                except PdfLimitError as exc:
                    raise HTTPException(status_code=413, detail=str(exc)) from exc
                except ValueError as exc:
                    raise HTTPException(status_code=400, detail=str(exc)) from exc
                layout_meta["source_format"] = "pdf"
            elif filename.endswith(".docx") or content[:4] == b"PK\x03\x04":
                try:
                    raw_text = extract_text_from_docx(content)
                except DocxLimitError as exc:
                    raise HTTPException(status_code=413, detail=str(exc)) from exc
                except ValueError as exc:
                    raise HTTPException(status_code=400, detail=str(exc)) from exc
                layout_meta = inspect_docx_layout(content)
            else:
                raw_text = content.decode("utf-8", errors="replace")
        elif text is not None:
            if len(text) > MAX_CV_BYTES:
                raise HTTPException(status_code=413, detail="CV text too large (max 10 MB)")
            raw_text = text

        if not raw_text.strip():
            raise HTTPException(status_code=400, detail="CV file or text is empty.")

        parsed = parse_cv_text(raw_text)
        sections = parse_cv_sections(raw_text)
        updated = update_profile(
            app.state.db,
            {
                "skills": parsed.skills,
                "languages": parsed.languages or ["en"],
                "target_roles": parsed.target_roles,
                "seniority": parsed.seniority,
                "headline": parsed.headline,
                "summary": sections.get("summary") or None,
            },
            raw_cv_text=parsed.raw_text,
            cv_sections=sections,
            cv_layout_meta=layout_meta,
        )
        return {
            "profile": updated,
            "extracted": {
                "skills_count": len(parsed.skills),
                "detected_stacks": parsed.detected_stacks,
                "source_format": layout_meta.get("source_format", "text"),
                "sections": sections,
                "layout_meta": layout_meta,
            },
        }

    @app.get("/api/profile/cv-sections")
    def api_get_cv_sections() -> dict[str, Any]:
        profile = get_profile(app.state.db)
        sections = profile.get("cv_sections") or (
            parse_cv_sections(profile["raw_cv_text"]) if profile.get("raw_cv_text") else {}
        )
        return {
            "cv_sections": sections,
            "cv_layout_meta": profile.get("cv_layout_meta") or {},
        }

    @app.put("/api/profile/cv-sections")
    def api_update_cv_sections(payload: CVSectionsUpdate) -> dict[str, Any]:
        profile = get_profile(app.state.db)
        merged = dict(profile.get("cv_sections") or {})
        changes = payload.model_dump(exclude_none=True)
        merged.update(changes)
        profile_updates: dict[str, Any] = {}
        for key in ("headline", "summary", "skills", "languages"):
            if key in changes:
                profile_updates[key] = changes[key]
        return update_profile(app.state.db, profile_updates, cv_sections=merged)

    @app.get("/api/cv-studio/design")
    def api_get_cv_design() -> dict[str, Any]:
        return get_cv_studio_metadata(app.state.db)

    @app.put("/api/cv-studio/design")
    def api_update_cv_design(payload: CVDesignUpdate) -> dict[str, Any]:
        try:
            updated = update_cv_design(app.state.db, payload.model_dump(exclude_none=True))
            return {"design": updated}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/cv-studio/photo")
    async def api_upload_cv_photo(file: UploadFile = File(...)) -> dict[str, Any]:
        content = await file.read(MAX_PHOTO_BYTES + 1)
        if len(content) > MAX_PHOTO_BYTES:
            raise HTTPException(status_code=413, detail="Photo file too large (max 2 MB)")
        try:
            updated = save_cv_photo_bytes(app.state.db, content)
            return {"design": updated}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/cv-studio/photo")
    def api_delete_cv_photo() -> dict[str, Any]:
        return {"design": delete_cv_photo(app.state.db)}

    @app.get("/api/profile/export.visual.html", response_class=HTMLResponse)
    def api_export_profile_visual_html() -> HTMLResponse:
        sections = _profile_export_sections()
        design = get_cv_design(app.state.db)
        doc = render_visual_cv_html(sections, design, title=str(sections["display_name"]))
        return HTMLResponse(content=doc)

    @app.get("/api/profile/export.docx")
    def api_export_profile_docx() -> Response:
        sections = _profile_export_sections()
        docx_bytes = render_ats_docx(sections, title=str(sections["display_name"]))
        return Response(
            content=docx_bytes,
            media_type=_DOCX_MIME,
            headers={"Content-Disposition": 'attachment; filename="yascareer-cv-ats.docx"'},
        )

    @app.get("/api/profile/export.pdf")
    def api_export_profile_pdf() -> Response:
        sections = _profile_export_sections()
        pdf_bytes = render_ats_pdf(sections, title=str(sections["display_name"]))
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": 'attachment; filename="yascareer-cv-ats.pdf"'},
        )

    @app.get("/api/profile/export.md", response_class=PlainTextResponse)
    def api_export_profile_markdown() -> PlainTextResponse:
        sections = _profile_export_sections()
        md = render_ats_markdown(sections, title=str(sections["display_name"]))
        return PlainTextResponse(
            content=md,
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="yascareer-cv-ats.md"'},
        )

    @app.get("/api/jobs/{job_id}/ats-audit")
    def api_job_ats_audit(job_id: int) -> dict[str, Any]:
        job = _get_job_or_404(job_id)
        profile = get_profile(app.state.db)
        return {"job_id": job_id, **audit_cv_for_job(profile, job)}

    @app.post("/api/jobs/{job_id}/tailor-cv")
    def api_tailor_cv_for_job(
        job_id: int, payload: CVTailorRequest | None = None
    ) -> dict[str, Any]:
        job = _get_job_or_404(job_id)
        profile = get_profile(app.state.db)
        built = build_tailored_cv(profile, job)
        title = (
            payload.title.strip()
            if payload and payload.title and payload.title.strip()
            else f"{job['title']} - {job['company']}"
        )
        app_id = payload.application_id if payload else None
        revision = save_cv_revision(
            app.state.db,
            profile_id=int(profile["id"]),
            job_id=job_id,
            application_id=app_id,
            title=title[:160],
            tailored_text=built["tailored_text"],
            sections=built["sections"],
            ats_audit=built["ats_audit"],
        )
        return revision

    @app.post("/api/jobs/{job_id}/prepare-pack")
    def api_prepare_application_pack(
        job_id: int, payload: PreparePackRequest | None = None
    ) -> dict[str, Any]:
        try:
            pack = prepare_application_pack(
                app.state.db,
                job_id,
                notes=payload.notes if payload else "",
                stage=payload.stage if payload else "ready_for_review",
            )
            app_obj = pack["application"]
            create_notification(
                app.state.db,
                kind="pack_ready",
                title=f"Tailored CV & letter ready: {app_obj['job_title']}",
                body=f"Prepared for {app_obj['job_company']}. Review and confirm when ready.",
                entity_type="application",
                entity_id=int(app_obj["id"]),
            )
            return pack
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/jobs/{job_id}/dismiss")
    def api_dismiss_job(job_id: int, payload: DismissJobRequest | None = None) -> dict[str, Any]:
        try:
            return dismiss_job(
                app.state.db,
                job_id,
                reason=payload.reason if payload else "dismissed",
                block_company=payload.block_company if payload else False,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/blocked-companies")
    def api_list_blocked_companies() -> list[dict[str, Any]]:
        return list_blocked_companies(app.state.db)

    @app.delete("/api/blocked-companies/{company_norm}")
    def api_unblock_company(company_norm: str) -> dict[str, Any]:
        return unblock_company(app.state.db, company_norm)

    @app.post("/api/jobs/{job_id}/interview-prep")
    def api_prepare_interview(
        job_id: int, payload: InterviewPrepRequest | None = None
    ) -> dict[str, Any]:
        try:
            prep = prepare_and_save_interview_prep(
                app.state.db,
                job_id,
                application_id=payload.application_id if payload else None,
            )
            create_notification(
                app.state.db,
                kind="interview_prep_ready",
                title=f"Interview prep ready: {prep['role_title']}",
                body=f"Tailored strengths, gaps, and questions prepared for {prep['company']}.",
                entity_type="interview_prep",
                entity_id=int(prep["id"]),
            )
            return prep
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/interview-preps")
    def api_list_interview_preps(job_id: int | None = Query(default=None)) -> list[dict[str, Any]]:
        return list_interview_preps(app.state.db, job_id=job_id)

    @app.get("/api/interview-preps/{prep_id}")
    def api_get_interview_prep(prep_id: int) -> dict[str, Any]:
        try:
            return get_interview_prep(app.state.db, prep_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/autopilot/config")
    def api_get_autopilot_config() -> dict[str, Any]:
        return get_autopilot_config(app.state.db)

    @app.put("/api/autopilot/config")
    def api_update_autopilot_config(payload: AutopilotConfigUpdate) -> dict[str, Any]:
        try:
            return update_autopilot_config(app.state.db, payload.model_dump(exclude_none=True))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/autopilot/run")
    async def api_run_autopilot() -> dict[str, Any]:
        return await run_autopilot_cycle(
            app.state.db,
            app.state.worker,
            trigger="manual",
            client=app.state.source_http_client,
            page_adapter=app.state.page_adapter,
        )

    @app.get("/api/autopilot/runs")
    def api_list_autopilot_runs(
        limit: int = Query(default=20, ge=1, le=100),
    ) -> list[dict[str, Any]]:
        return list_autopilot_runs(app.state.db, limit=limit)

    @app.get("/api/digest")
    def api_daily_digest(hours: int = Query(default=24, ge=1, le=168)) -> dict[str, Any]:
        return build_daily_digest(app.state.db, hours=hours)

    @app.get("/api/cv/revisions")
    def api_list_cv_revisions(
        job_id: int | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
    ) -> list[dict[str, Any]]:
        return list_cv_revisions(app.state.db, job_id=job_id, limit=limit)

    @app.get("/api/cv/revisions/{revision_id}")
    def api_get_cv_revision(revision_id: int) -> dict[str, Any]:
        try:
            return get_cv_revision(app.state.db, revision_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.put("/api/cv/revisions/{revision_id}")
    def api_update_cv_revision(revision_id: int, payload: CVRevisionUpdate) -> dict[str, Any]:
        try:
            return update_cv_revision(
                app.state.db,
                revision_id,
                title=payload.title,
                tailored_text=payload.tailored_text,
                sections=payload.sections,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.delete("/api/cv/revisions/{revision_id}")
    def api_delete_cv_revision(revision_id: int) -> dict[str, int]:
        try:
            delete_cv_revision(app.state.db, revision_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"deleted": revision_id}

    @app.get("/api/cv/revisions/{revision_id}/export.visual.html", response_class=HTMLResponse)
    def api_export_cv_revision_visual_html(revision_id: int) -> HTMLResponse:
        try:
            rev = get_cv_revision(app.state.db, revision_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        design = get_cv_design(app.state.db)
        doc = render_visual_cv_html(
            rev["sections"], design, title=rev["title"] or "Curriculum Vitae"
        )
        return HTMLResponse(content=doc)

    @app.get("/api/cv/revisions/{revision_id}/export.docx")
    def api_export_cv_revision_docx(revision_id: int) -> Response:
        try:
            rev = get_cv_revision(app.state.db, revision_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        docx_bytes = render_ats_docx(rev["sections"], title=rev["title"] or "Curriculum Vitae")
        filename = f"yascareer-cv-revision-{revision_id}.docx"
        return Response(
            content=docx_bytes,
            media_type=_DOCX_MIME,
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.get("/api/cv/revisions/{revision_id}/export.pdf")
    def api_export_cv_revision_pdf(revision_id: int) -> Response:
        try:
            rev = get_cv_revision(app.state.db, revision_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        pdf_bytes = render_ats_pdf(rev["sections"], title=rev["title"] or "Curriculum Vitae")
        filename = f"yascareer-cv-revision-{revision_id}.pdf"
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.get("/api/cv/revisions/{revision_id}/export.md", response_class=PlainTextResponse)
    def api_export_cv_revision_markdown(revision_id: int) -> PlainTextResponse:
        try:
            rev = get_cv_revision(app.state.db, revision_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        md = render_ats_markdown(rev["sections"], title=rev["title"] or "Curriculum Vitae")
        filename = f"yascareer-cv-revision-{revision_id}.md"
        return PlainTextResponse(
            content=md,
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.get("/api/auto-apply/config")
    def api_get_auto_apply_config() -> dict[str, Any]:
        return get_auto_apply_config(app.state.db)

    @app.put("/api/auto-apply/config")
    def api_update_auto_apply_config(payload: AutoApplyConfigUpdate) -> dict[str, Any]:
        try:
            return update_auto_apply_config(app.state.db, payload.model_dump(exclude_none=True))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/auto-apply/preview")
    def api_preview_auto_apply(payload: AutoApplyRunRequest | None = None) -> dict[str, Any]:
        override = payload.model_dump(exclude_none=True) if payload else None
        return preview_auto_apply(app.state.db, config_override=override)

    @app.post("/api/auto-apply/run")
    def api_run_auto_apply(payload: AutoApplyRunRequest | None = None) -> dict[str, Any]:
        override = payload.model_dump(exclude_none=True) if payload else None
        run = run_auto_apply(app.state.db, config_override=override)
        if run.get("prepared_count", 0) > 0:
            create_notification(
                app.state.db,
                kind="auto_apply_ready",
                title=f"Auto-Apply prepared {run['prepared_count']} application(s)",
                body=(
                    f"Run #{run['id']} tailored CVs and cover letters. "
                    "Review and type CONFIRM SEND when ready."
                ),
                entity_type="auto_apply",
                entity_id=int(run["id"]),
            )
        return run

    @app.get("/api/auto-apply/runs")
    def api_list_auto_apply_runs(
        limit: int = Query(default=25, ge=1, le=100),
    ) -> list[dict[str, Any]]:
        return list_auto_apply_runs(app.state.db, limit=limit)

    @app.get("/api/auto-apply/runs/{run_id}")
    def api_get_auto_apply_run(run_id: int) -> dict[str, Any]:
        try:
            return get_auto_apply_run(app.state.db, run_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/auto-apply/runs/{run_id}/confirm")
    def api_confirm_auto_apply_run(
        run_id: int, payload: AutoApplyConfirmRequest
    ) -> dict[str, Any]:
        try:
            res = confirm_auto_apply_run(
                app.state.db,
                run_id,
                confirmed_by_user=payload.confirmed_by_user,
                confirmation_phrase=payload.confirmation_phrase,
                item_ids=payload.item_ids,
            )
            if res.get("receipts"):
                create_notification(
                    app.state.db,
                    kind="auto_apply_confirmed",
                    title=f"Confirmed {len(res['receipts'])} application(s) in Run #{run_id}",
                    body="Receipts recorded locally in your application log.",
                    entity_type="auto_apply",
                    entity_id=run_id,
                )
            return res
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ConfirmationRequiredError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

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
        try:
            resolve_source_url(payload.adapter_type, payload.config)
        except BlockedSourceError as exc:
            raise HTTPException(status_code=403, detail=redact_sensitive(str(exc))) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=redact_sensitive(str(exc))) from exc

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

    @app.patch("/api/sources/{source_id}")
    def api_update_source(source_id: int, payload: SourceUpdate) -> dict[str, Any]:
        conn = app.state.db
        row = conn.execute("SELECT * FROM sources WHERE id = ?", (source_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Source not found")
        updates: dict[str, Any] = {}
        if payload.name is not None:
            updates["name"] = payload.name
        if payload.config is not None:
            try:
                resolve_source_url(row["adapter_type"], payload.config)
            except BlockedSourceError as exc:
                raise HTTPException(status_code=403, detail=redact_sensitive(str(exc))) from exc
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=redact_sensitive(str(exc))) from exc
            updates["config_json"] = json.dumps(payload.config)
        if payload.rate_limit_seconds is not None:
            updates["rate_limit_seconds"] = max(0.5, payload.rate_limit_seconds)
        if payload.enabled is not None:
            updates["enabled"] = 1 if payload.enabled else 0
        if updates:
            updates["updated_at"] = utc_now()
            set_clause = ", ".join(f"{k} = ?" for k in updates)
            with conn:
                conn.execute(
                    f"UPDATE sources SET {set_clause} WHERE id = ?",
                    list(updates.values()) + [source_id],
                )
        updated = conn.execute("SELECT * FROM sources WHERE id = ?", (source_id,)).fetchone()
        return {
            "id": updated["id"],
            "name": updated["name"],
            "enabled": bool(updated["enabled"]),
            "rate_limit_seconds": updated["rate_limit_seconds"],
        }

    @app.delete("/api/sources/{source_id}")
    def api_delete_source(source_id: int) -> dict[str, Any]:
        conn = app.state.db
        with conn:
            cur = conn.execute("DELETE FROM sources WHERE id = ?", (source_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Source not found")
        return {"deleted": source_id}

    @app.post("/api/sources/{source_id}/validate")
    async def api_validate_source(source_id: int) -> dict[str, Any]:
        conn = app.state.db
        row = conn.execute("SELECT * FROM sources WHERE id = ?", (source_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Source not found")
        config = json.loads(row["config_json"] or "{}")
        result = await validate_source_connection(row["adapter_type"], config)
        now = utc_now()
        with conn:
            conn.execute(
                "UPDATE sources SET last_run_at = ?, last_status = ?, "
                "last_error = ?, updated_at = ? WHERE id = ?",
                (
                    now,
                    result["status"],
                    None if result["ok"] else result["message"],
                    now,
                    source_id,
                ),
            )
        return {"source_id": source_id, **result}

    @app.post("/api/sources/{source_id}/sync")
    async def api_sync_source(
        source_id: int, limit: int = Query(default=25, ge=1, le=100)
    ) -> dict[str, Any]:
        conn = app.state.db
        row = conn.execute("SELECT * FROM sources WHERE id = ?", (source_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Source not found")
        try:
            result = await sync_source(
                conn,
                row,
                limit=limit,
                client=app.state.source_http_client,
                page_adapter=app.state.page_adapter,
            )
            app.state.worker._score_all_active()
            return result
        except BlockedSourceError as exc:
            err = mark_source_failure(conn, source_id, exc)
            raise HTTPException(status_code=403, detail=err) from exc
        except RateLimitedError as exc:
            err = mark_source_failure(conn, source_id, exc)
            headers = {"Retry-After": str(int(exc.retry_after) + 1)} if exc.retry_after else None
            raise HTTPException(status_code=429, detail=err, headers=headers) from exc
        except Exception as exc:
            err = mark_source_failure(conn, source_id, exc)
            raise HTTPException(status_code=502, detail=err) from exc

    @app.get("/api/sources/presets")
    def api_source_presets() -> dict[str, Any]:
        return {"packs": list_packs(app.state.db)}

    @app.post("/api/sources/presets/toggle")
    def api_toggle_presets(payload: PresetToggle) -> dict[str, Any]:
        try:
            touched = set_presets_enabled(
                app.state.db, enabled=payload.enabled, key=payload.key, pack=payload.pack
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Unknown preset or pack") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"source_ids": touched, "packs": list_packs(app.state.db)}

    @app.post("/api/sources/presets/country")
    def api_apply_country_pack(payload: CountryPackApply) -> dict[str, Any]:
        if payload.auto_stack:
            profile = get_profile(app.state.db)
            result = apply_profile_source_defaults(
                app.state.db,
                country_code=payload.country,
                skills=profile.get("skills") or [],
                include_global=payload.include_global,
            )
        else:
            result = apply_country_defaults(
                app.state.db, payload.country, include_global=payload.include_global
            )
        return {**result, "packs": list_packs(app.state.db)}

    @app.post("/api/sources/detect")
    async def api_detect_source(payload: SourceDetect) -> dict[str, Any]:
        try:
            result = await detect_ats_source(
                payload.url,
                client=app.state.source_http_client,
                page_adapter=app.state.page_adapter,
            )
        except BlockedSourceError as exc:
            raise HTTPException(status_code=403, detail=redact_sensitive(str(exc))) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=redact_sensitive(str(exc))) from exc
        except DetectionError as exc:
            raise HTTPException(status_code=502, detail=redact_sensitive(str(exc))) from exc

        result["added"] = False
        result["source_id"] = None
        if not (payload.add and result["detected"]):
            return result
        if not result["validation"]["ok"]:
            result["message"] = f"Not added: {result['validation']['message']}"
            return result

        conn = app.state.db
        for row in conn.execute(
            "SELECT id, config_json FROM sources WHERE adapter_type = ?",
            (result["adapter_type"],),
        ).fetchall():
            if json.loads(row["config_json"] or "{}") == result["config"]:
                result["source_id"] = row["id"]
                result["message"] = "This company is already tracked."
                return result
        now = utc_now()
        with conn:
            cur = conn.execute(
                """
                INSERT INTO sources (
                    name, adapter_type, config_json, rate_limit_seconds,
                    enabled, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 1, ?, ?)
                """,
                (
                    (payload.name or result["name"]).strip()[:120],
                    result["adapter_type"],
                    json.dumps(result["config"]),
                    max(0.5, float(result["rate_limit_seconds"])),
                    now,
                    now,
                ),
            )
        result["added"] = True
        result["source_id"] = cur.lastrowid
        return result

    @app.get("/api/jobs")
    def api_list_jobs(
        query: str = "",
        work_model: str = "",
        country: str = "",
        status: str = "active",
        include_duplicates: bool = False,
        saved_only: bool = False,
        shortlisted_only: bool = False,
        sort: str = Query(default="score"),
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
            sort=sort,
            limit=limit,
            offset=offset,
        )

    @app.post("/api/jobs/live-search")
    async def api_live_search_jobs(payload: LiveSearchRequest) -> dict[str, Any]:
        conn = app.state.db
        try:
            summary = await live_search_jobs(
                conn,
                query=payload.query,
                country=payload.country,
                work_model=payload.work_model,
                limit=payload.limit,
                client=app.state.source_http_client,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        if summary["added"] or summary["updated"]:
            app.state.worker._score_all_active()

        server_urls = summary.pop("server_matched_urls", [])
        jobs = search_jobs(
            conn,
            query=summary["query"],
            work_model=summary["work_model"],
            country=summary["country"],
            limit=payload.limit,
        )
        # Bundesagentur matches `was=` against the full remote posting, while its list
        # response only includes title/profession; keep those returned rows visible.
        if server_urls:
            seen_ids = {j["id"] for j in jobs}
            placeholders = ",".join("?" for _ in server_urls)
            extra_rows = conn.execute(
                f"""
                SELECT j.*, s.name AS source_name
                FROM jobs j
                LEFT JOIN sources s ON s.id = j.source_id
                WHERE j.canonical_url IN ({placeholders})
                  AND j.posting_status = 'active'
                  AND j.duplicate_of_id IS NULL
                ORDER BY COALESCE(j.score, -1) DESC, j.id DESC
                """,
                server_urls,
            ).fetchall()
            for row in extra_rows:
                item = _row_to_job(row)
                if item["id"] not in seen_ids:
                    jobs.append(item)
                    seen_ids.add(item["id"])
            jobs.sort(key=lambda j: (j["score"] if j["score"] is not None else -1), reverse=True)
            jobs = jobs[: payload.limit]

        return {**summary, "jobs": jobs}

    @app.post("/api/jobs/import-alerts")
    def api_import_job_alerts(payload: JobAlertImportRequest) -> dict[str, Any]:
        parsed = parse_job_alert(
            subject=payload.subject,
            sender=payload.sender,
            body=payload.body,
            source_hint=payload.source_hint,
        )
        provider = str(parsed["provider"])
        jobs = parsed["jobs"]
        if not jobs:
            return {
                "provider": provider,
                "source_id": None,
                "imported": 0,
                "inserted": 0,
                "updated": 0,
                "duplicates": 0,
                "scored": 0,
            }
        conn = app.state.db
        source_id = get_or_create_alert_source(conn, provider)
        counts = upsert_jobs(conn, source_id, jobs)
        scored = app.state.worker._score_all_active()
        record_event(
            conn,
            "source",
            source_id,
            "job_alerts_imported",
            f"Imported {len(jobs)} job alert(s) from {provider}",
        )
        return {
            "provider": provider,
            "source_id": source_id,
            "imported": len(jobs),
            **counts,
            "scored": scored,
        }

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
        rows = app.state.db.execute("SELECT * FROM queue_jobs ORDER BY id DESC LIMIT 50").fetchall()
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
        if job_type not in ("fetch_source", "score_jobs"):
            raise HTTPException(status_code=400, detail="Unknown job_type")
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

    @app.get("/api/applications")
    def api_list_applications() -> list[dict[str, Any]]:
        return list_applications(app.state.db)

    @app.post("/api/applications")
    def api_create_application(payload: ApplicationCreate) -> dict[str, Any]:
        try:
            return create_application(app.state.db, payload.job_id, payload.notes)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/applications/{app_id}")
    def api_get_application(app_id: int) -> dict[str, Any]:
        try:
            return get_application(app.state.db, app_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.put("/api/applications/{app_id}")
    def api_update_application(app_id: int, payload: ApplicationUpdate) -> dict[str, Any]:
        try:
            return update_application(app.state.db, app_id, payload.model_dump())
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ConfirmationRequiredError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/ai")
    def api_ai() -> dict[str, Any]:
        saved = get_settings(app.state.db)
        return {**ai.status(), "provider": saved["ai_provider"], "model": saved["ai_model"]}

    @app.post("/api/ai/pull")
    def api_ai_pull(payload: dict[str, str]) -> dict[str, str]:
        try:
            ai.start_pull(payload.get("model", ""))
        except ai.AIError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"status": "started"}

    @app.post("/api/applications/{app_id}/ai-draft")
    def api_ai_draft(app_id: int, payload: dict[str, str]) -> dict[str, Any]:
        kind = "cv" if payload.get("kind") == "cv" else "cover"
        try:
            found = get_application(app.state.db, app_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        row = app.state.db.execute("SELECT * FROM jobs WHERE id = ?", (found["job_id"],)).fetchone()
        saved = get_settings(app.state.db)
        profile = get_profile(app.state.db)
        draft = found["cv_draft" if kind == "cv" else "cover_letter_draft"] or ""
        prompt = ai.draft_prompt(kind, profile, dict(row) if row else {}, draft)
        try:
            text = ai.generate(saved["ai_provider"], saved["ai_model"], prompt)
            return {"text": text, "grounding": verify_grounding_diff(profile, text)}
        except ai.AIError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/applications/{app_id}/submit")
    def api_submit_application(app_id: int, payload: ApplicationSubmitRequest) -> dict[str, Any]:
        try:
            return submit_application_with_confirmation(
                app.state.db,
                app_id,
                confirmed_by_user=payload.confirmed_by_user,
                confirmation_phrase=payload.confirmation_phrase,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ConfirmationRequiredError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @app.get("/api/applications/{app_id}/export", response_class=PlainTextResponse)
    def api_export_application(app_id: int) -> str:
        try:
            return export_application_markdown(app.state.db, app_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/applications/{app_id}/export.visual.html", response_class=HTMLResponse)
    def api_export_application_visual_html(app_id: int) -> HTMLResponse:
        try:
            app_obj = get_application(app.state.db, app_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        rev_id = app_obj.get("cv_revision_id")
        if rev_id is not None:
            rev = get_cv_revision(app.state.db, int(rev_id))
            sections = rev["sections"]
        else:
            sections = _profile_export_sections()
        design = get_cv_design(app.state.db)
        doc = render_visual_cv_html(
            sections,
            design,
            title=f"{app_obj['job_title']} - {app_obj['job_company']}",
        )
        return HTMLResponse(content=doc)

    @app.get("/api/applications/{app_id}/cover-letter.visual.html", response_class=HTMLResponse)
    def api_export_application_cover_letter_visual_html(app_id: int) -> HTMLResponse:
        try:
            app_obj = get_application(app.state.db, app_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        rev_id = app_obj.get("cv_revision_id")
        if rev_id is not None:
            rev = get_cv_revision(app.state.db, int(rev_id))
            sections = rev["sections"]
        else:
            sections = _profile_export_sections()
        design = get_cv_design(app.state.db)
        doc = render_visual_cover_letter_html(
            sections,
            design,
            cover_letter_text=str(app_obj.get("cover_letter_draft") or ""),
            company=str(app_obj.get("job_company") or ""),
            role_title=str(app_obj.get("job_title") or ""),
            language=str(sections.get("document_language") or "") or None,
        )
        return HTMLResponse(content=doc)

    @app.get("/api/applications/{app_id}/export.docx")
    def api_export_application_docx(app_id: int) -> Response:
        try:
            app_obj = get_application(app.state.db, app_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        rev_id = app_obj.get("cv_revision_id")
        if rev_id is not None:
            rev = get_cv_revision(app.state.db, int(rev_id))
            sections = rev["sections"]
        else:
            sections = _profile_export_sections()
        docx_bytes = render_ats_docx(
            sections, title=f"{app_obj['job_title']} - {app_obj['job_company']}"
        )
        filename = f"yascareer-application-{app_id}-cv.docx"
        return Response(
            content=docx_bytes,
            media_type=_DOCX_MIME,
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.get("/api/applications/{app_id}/export.pdf")
    def api_export_application_pdf(app_id: int) -> Response:
        try:
            app_obj = get_application(app.state.db, app_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        rev_id = app_obj.get("cv_revision_id")
        if rev_id is not None:
            rev = get_cv_revision(app.state.db, int(rev_id))
            sections = rev["sections"]
        else:
            sections = _profile_export_sections()
        pdf_bytes = render_ats_pdf(
            sections, title=f"{app_obj['job_title']} - {app_obj['job_company']}"
        )
        filename = f"yascareer-application-{app_id}-cv.pdf"
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.get("/api/interviews")
    def api_list_interviews() -> list[dict[str, Any]]:
        rows = app.state.db.execute(
            "SELECT * FROM interviews ORDER BY scheduled_for ASC"
        ).fetchall()
        return [dict(r) for r in rows]

    @app.post("/api/interviews")
    def api_create_interview(payload: InterviewCreate) -> dict[str, Any]:
        conn = app.state.db
        app_row = conn.execute(
            "SELECT id FROM applications WHERE id = ?", (payload.application_id,)
        ).fetchone()
        if app_row is None:
            raise HTTPException(status_code=404, detail="Application not found")
        now = utc_now()
        with conn:
            cur = conn.execute(
                """
                INSERT INTO interviews (
                    application_id, scheduled_for, interview_type,
                    location_or_link, notes, status, created_at
                ) VALUES (?, ?, ?, ?, ?, 'scheduled', ?)
                """,
                (
                    payload.application_id,
                    payload.scheduled_for,
                    payload.interview_type,
                    payload.location_or_link,
                    payload.notes,
                    now,
                ),
            )
            record_event(
                conn,
                "application",
                payload.application_id,
                "interview_scheduled",
                f"Interview ({payload.interview_type}) scheduled for {payload.scheduled_for}",
            )
        return {"id": cur.lastrowid, "status": "scheduled"}

    @app.patch("/api/interviews/{interview_id}")
    def api_update_interview(interview_id: int, payload: InterviewUpdate) -> dict[str, Any]:
        conn = app.state.db
        row = conn.execute("SELECT * FROM interviews WHERE id = ?", (interview_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Interview not found")
        updates: dict[str, Any] = {}
        if payload.status is not None:
            if payload.status not in ("scheduled", "completed", "cancelled"):
                raise HTTPException(status_code=400, detail="Invalid interview status")
            updates["status"] = payload.status
        if payload.scheduled_for is not None:
            updates["scheduled_for"] = payload.scheduled_for
        if payload.notes is not None:
            updates["notes"] = payload.notes
        if updates:
            set_clause = ", ".join(f"{k} = ?" for k in updates)
            with conn:
                conn.execute(
                    f"UPDATE interviews SET {set_clause} WHERE id = ?",
                    list(updates.values()) + [interview_id],
                )
                record_event(
                    conn,
                    "application",
                    row["application_id"],
                    "interview_updated",
                    "Interview updated: " + ", ".join(sorted(updates)),
                )
        updated = conn.execute("SELECT * FROM interviews WHERE id = ?", (interview_id,)).fetchone()
        return dict(updated)

    @app.post("/api/emails/import")
    def api_import_email(payload: EmailImportRequest) -> dict[str, Any]:
        return import_manual_email(
            app.state.db,
            application_id=payload.application_id,
            subject=payload.subject,
            sender=payload.sender,
            body=payload.body,
        )

    return app


app = create_app()
