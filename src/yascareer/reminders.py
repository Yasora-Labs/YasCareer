"""Reminders derived from follow-up dates and scheduled interviews (no background push)."""

from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta
from typing import Any


def _status(due: date, today: date) -> str:
    if due < today:
        return "overdue"
    return "today" if due == today else "upcoming"


def build_reminders(
    conn: sqlite3.Connection, days: int = 14, today: date | None = None
) -> list[dict[str, Any]]:
    today = today or date.today()
    horizon = today + timedelta(days=days)
    items: list[dict[str, Any]] = []
    apps = conn.execute(
        """SELECT a.id, a.follow_up_date, a.stage, j.title, j.company
           FROM applications a JOIN jobs j ON j.id = a.job_id
           WHERE a.follow_up_date IS NOT NULL AND a.follow_up_date != ''
             AND a.stage NOT IN ('rejected', 'withdrawn', 'offer')"""
    ).fetchall()
    for r in apps:
        try:
            due = date.fromisoformat(r["follow_up_date"])
        except ValueError:
            continue
        if due <= horizon:
            items.append(
                {
                    "kind": "follow_up",
                    "application_id": r["id"],
                    "title": f"Follow up: {r['title']} ({r['company']})",
                    "due": r["follow_up_date"],
                    "status": _status(due, today),
                }
            )
    ivs = conn.execute(
        """SELECT i.id, i.application_id, i.scheduled_for, i.interview_type, j.title, j.company
           FROM interviews i JOIN applications a ON a.id = i.application_id
           JOIN jobs j ON j.id = a.job_id WHERE i.status = 'scheduled'"""
    ).fetchall()
    for r in ivs:
        try:
            when = datetime.fromisoformat(r["scheduled_for"].replace("Z", "+00:00"))
        except ValueError:
            continue
        if when.date() <= horizon:
            items.append(
                {
                    "kind": "interview",
                    "application_id": r["application_id"],
                    "title": f"Interview ({r['interview_type']}): {r['title']} ({r['company']})",
                    "due": r["scheduled_for"],
                    "status": _status(when.date(), today),
                }
            )
    order = {"overdue": 0, "today": 1, "upcoming": 2}
    return sorted(items, key=lambda i: (order[i["status"]], i["due"]))
