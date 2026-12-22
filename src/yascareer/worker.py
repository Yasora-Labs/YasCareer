"""Bounded async background queue worker with pause/resume/cancel and crash recovery."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from typing import Any

from yascareer.adapters import fetch_source_jobs
from yascareer.db import redact_sensitive, utc_now
from yascareer.repository import get_profile, record_event, upsert_jobs
from yascareer.scoring import score_job


class QueueWorker:
    """In-process bounded background queue worker backed by SQLite."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        *,
        max_concurrency: int = 2,
        task_timeout_seconds: float = 30.0,
    ) -> None:
        self.conn = conn
        self.semaphore = asyncio.Semaphore(max_concurrency)
        self.task_timeout_seconds = task_timeout_seconds
        self._active_tasks: dict[int, asyncio.Task[None]] = {}
        self._loop_task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()

    def recover_crashed_jobs(self) -> int:
        """Reset any 'running' queue_jobs left by an unexpected shutdown back to 'pending'."""
        now = utc_now()
        with self.conn:
            cur = self.conn.execute(
                "UPDATE queue_jobs SET status = 'pending', updated_at = ? WHERE status = 'running'",
                (now,),
            )
            count = cur.rowcount
            if count > 0:
                record_event(
                    self.conn,
                    "queue",
                    None,
                    "queue_recovered",
                    f"Recovered {count} interrupted queue job(s)",
                )
        return count

    def enqueue(
        self,
        job_type: str,
        *,
        source_id: int | None = None,
        payload: dict[str, Any] | None = None,
        max_attempts: int = 3,
    ) -> int:
        now = utc_now()
        with self.conn:
            cur = self.conn.execute(
                """
                INSERT INTO queue_jobs (
                    source_id, job_type, status, attempts, max_attempts,
                    progress_current, progress_total, payload_json,
                    scheduled_at, created_at, updated_at
                ) VALUES (?, ?, 'pending', 0, ?, 0, 0, ?, ?, ?, ?)
                """,
                (source_id, job_type, max_attempts, json.dumps(payload or {}), now, now, now),
            )
            return int(cur.lastrowid)

    def pause(self, queue_id: int) -> bool:
        now = utc_now()
        with self.conn:
            cur = self.conn.execute(
                "UPDATE queue_jobs SET status = 'paused', updated_at = ? "
                "WHERE id = ? AND status IN ('pending', 'running')",
                (now, queue_id),
            )
        task = self._active_tasks.get(queue_id)
        if task and not task.done():
            task.cancel()
        return cur.rowcount > 0

    def resume(self, queue_id: int) -> bool:
        now = utc_now()
        with self.conn:
            cur = self.conn.execute(
                "UPDATE queue_jobs SET status = 'pending', updated_at = ? "
                "WHERE id = ? AND status = 'paused'",
                (now, queue_id),
            )
        return cur.rowcount > 0

    def cancel(self, queue_id: int) -> bool:
        now = utc_now()
        with self.conn:
            cur = self.conn.execute(
                "UPDATE queue_jobs SET status = 'cancelled', finished_at = ?, updated_at = ? "
                "WHERE id = ? AND status IN ('pending', 'running', 'paused')",
                (now, now, queue_id),
            )
        task = self._active_tasks.get(queue_id)
        if task and not task.done():
            task.cancel()
        return cur.rowcount > 0

    async def process_one(self, queue_id: int) -> None:
        row = self.conn.execute("SELECT * FROM queue_jobs WHERE id = ?", (queue_id,)).fetchone()
        if row is None or row["status"] in ("cancelled", "paused", "completed"):
            return

        now = utc_now()
        attempts = int(row["attempts"]) + 1
        with self.conn:
            self.conn.execute(
                "UPDATE queue_jobs SET status = 'running', attempts = ?, started_at = ?, "
                "error_message = NULL, updated_at = ? WHERE id = ?",
                (attempts, now, now, queue_id),
            )

        try:
            async with self.semaphore:
                await asyncio.wait_for(self._execute_job(row), timeout=self.task_timeout_seconds)
            # Re-check if paused/cancelled while running
            latest = self.conn.execute(
                "SELECT status FROM queue_jobs WHERE id = ?", (queue_id,)
            ).fetchone()
            if latest and latest["status"] in ("paused", "cancelled"):
                return
            done_at = utc_now()
            with self.conn:
                self.conn.execute(
                    "UPDATE queue_jobs SET status = 'completed', finished_at = ?, updated_at = ? "
                    "WHERE id = ?",
                    (done_at, done_at, queue_id),
                )
        except asyncio.CancelledError:
            # Pause or cancel already updated DB status
            return
        except Exception as exc:
            err = redact_sensitive(str(exc))
            max_attempts = int(row["max_attempts"])
            next_status = "pending" if attempts < max_attempts else "failed"
            fail_at = utc_now()
            with self.conn:
                self.conn.execute(
                    "UPDATE queue_jobs SET status = ?, error_message = ?, "
                    "finished_at = CASE WHEN ? = 'failed' THEN ? ELSE NULL END, "
                    "updated_at = ? WHERE id = ?",
                    (next_status, err, next_status, fail_at, fail_at, queue_id),
                )
                record_event(self.conn, "queue", queue_id, "queue_error", err)

    async def _execute_job(self, row: sqlite3.Row) -> None:
        job_type = row["job_type"]
        queue_id = int(row["id"])
        payload = json.loads(row["payload_json"] or "{}")

        if job_type == "fetch_source":
            source_id = row["source_id"]
            src = self.conn.execute("SELECT * FROM sources WHERE id = ?", (source_id,)).fetchone()
            if src is None:
                raise ValueError(f"Source {source_id} not found")
            cfg = json.loads(src["config_json"] or "{}")
            limit = int(payload.get("limit", 25))
            jobs = await fetch_source_jobs(
                src["adapter_type"],
                cfg,
                rate_limit_seconds=float(src["rate_limit_seconds"]),
                limit=limit,
            )
            with self.conn:
                self.conn.execute(
                    "UPDATE queue_jobs SET progress_total = ?, progress_current = ?, "
                    "updated_at = ? WHERE id = ?",
                    (len(jobs), len(jobs), utc_now(), queue_id),
                )
            upsert_jobs(self.conn, source_id, jobs)
            self._score_all_active(weights=payload.get("weights"))
            with self.conn:
                self.conn.execute(
                    "UPDATE sources SET last_run_at = ?, last_status = 'ok', "
                    "last_error = NULL, updated_at = ? WHERE id = ?",
                    (utc_now(), utc_now(), source_id),
                )
            return

        if job_type == "score_jobs":
            self._score_all_active(weights=payload.get("weights"), queue_id=queue_id)
            return

        raise ValueError(f"Unknown queue job_type: {job_type}")

    def _score_all_active(
        self, weights: dict[str, float] | None = None, queue_id: int | None = None
    ) -> int:
        profile = get_profile(self.conn)
        rows = self.conn.execute(
            "SELECT * FROM jobs WHERE posting_status = 'active'"
        ).fetchall()
        total = len(rows)
        with self.conn:
            for idx, r in enumerate(rows, start=1):
                job_dict = {
                    "title": r["title"],
                    "description": r["description"],
                    "requirements": json.loads(r["requirements_json"] or "[]"),
                    "work_model": r["work_model"],
                    "travel_required": r["travel_required"],
                    "languages": json.loads(r["languages_json"] or "[]"),
                    "country": r["country"],
                    "salary_min": r["salary_min"],
                    "salary_max": r["salary_max"],
                }
                result = score_job(job_dict, profile, weights=weights)
                self.conn.execute(
                    "UPDATE jobs SET score = ?, score_breakdown_json = ? WHERE id = ?",
                    (result["score"], json.dumps(result), r["id"]),
                )
            if queue_id is not None:
                self.conn.execute(
                    "UPDATE queue_jobs SET progress_total = ?, progress_current = ?, "
                    "updated_at = ? WHERE id = ?",
                    (total, total, utc_now(), queue_id),
                )
        return total

    async def run_pending_once(self) -> int:
        """Process all currently pending jobs once (useful for tests and CLI)."""
        pending = self.conn.execute(
            "SELECT id FROM queue_jobs WHERE status = 'pending' ORDER BY id ASC"
        ).fetchall()
        if not pending:
            return 0
        tasks = [asyncio.create_task(self.process_one(int(r["id"]))) for r in pending]
        for r, t in zip(pending, tasks):
            self._active_tasks[int(r["id"])] = t
        await asyncio.gather(*tasks, return_exceptions=True)
        for r in pending:
            self._active_tasks.pop(int(r["id"]), None)
        return len(pending)

    def start_background_loop(self, poll_interval: float = 2.0) -> None:
        if self._loop_task is not None and not self._loop_task.done():
            return
        self._stop_event.clear()

        async def _loop() -> None:
            while not self._stop_event.is_set():
                await self.run_pending_once()
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=poll_interval)
                except asyncio.TimeoutError:
                    pass

        self._loop_task = asyncio.create_task(_loop())

    async def stop_background_loop(self) -> None:
        self._stop_event.set()
        if self._loop_task is not None:
            self._loop_task.cancel()
            try:
                await self._loop_task
            except asyncio.CancelledError:
                pass
