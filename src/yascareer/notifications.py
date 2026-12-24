"""Local in-app and desktop notification center for Autopilot, Auto-Apply, and new jobs."""

from __future__ import annotations

import sqlite3
from typing import Any

from yascareer.db import redact_sensitive, utc_now


def create_notification(
    conn: sqlite3.Connection,
    *,
    kind: str,
    title: str,
    body: str = "",
    entity_type: str | None = None,
    entity_id: int | None = None,
) -> dict[str, Any]:
    """Persist a local notification for the user (never sent externally)."""
    now = utc_now()
    safe_title = redact_sensitive(title.strip())[:180]
    safe_body = redact_sensitive(body.strip())[:500]
    with conn:
        cur = conn.execute(
            """
            INSERT INTO notifications (
                kind, title, body, entity_type, entity_id, is_read, created_at
            ) VALUES (?, ?, ?, ?, ?, 0, ?)
            """,
            (kind, safe_title, safe_body, entity_type, entity_id, now),
        )
        nid = int(cur.lastrowid)
    return get_notification(conn, nid)


def get_notification(conn: sqlite3.Connection, notification_id: int) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM notifications WHERE id = ?", (notification_id,)
    ).fetchone()
    if row is None:
        raise KeyError(f"Notification {notification_id} not found")
    return {
        "id": row["id"],
        "kind": row["kind"],
        "title": row["title"],
        "body": row["body"],
        "entity_type": row["entity_type"],
        "entity_id": row["entity_id"],
        "read": bool(row["is_read"]),
        "created_at": row["created_at"],
    }


def list_notifications(
    conn: sqlite3.Connection, *, unread_only: bool = False, limit: int = 50
) -> dict[str, Any]:
    where = "WHERE is_read = 0" if unread_only else ""
    rows = conn.execute(
        f"SELECT * FROM notifications {where} ORDER BY id DESC LIMIT ?",
        (limit,),
    ).fetchall()
    unread_count = conn.execute(
        "SELECT COUNT(*) FROM notifications WHERE is_read = 0"
    ).fetchone()[0]
    items = [
        {
            "id": r["id"],
            "kind": r["kind"],
            "title": r["title"],
            "body": r["body"],
            "entity_type": r["entity_type"],
            "entity_id": r["entity_id"],
            "read": bool(r["is_read"]),
            "created_at": r["created_at"],
        }
        for r in rows
    ]
    return {"unread_count": int(unread_count), "items": items}


def mark_notification_read(conn: sqlite3.Connection, notification_id: int) -> dict[str, Any]:
    with conn:
        cur = conn.execute(
            "UPDATE notifications SET is_read = 1 WHERE id = ?", (notification_id,)
        )
    if cur.rowcount == 0:
        raise KeyError(f"Notification {notification_id} not found")
    return get_notification(conn, notification_id)


def mark_all_notifications_read(conn: sqlite3.Connection) -> dict[str, int]:
    with conn:
        cur = conn.execute("UPDATE notifications SET is_read = 1 WHERE is_read = 0")
    return {"marked_read": int(cur.rowcount)}
