"""Local-only 1-5 star rating. Stored in app_settings; nothing is sent anywhere.

GitHub has no star rating beyond repo stars, so after rating we only *offer* links: the repo page
(to star it) and a prefilled new-issue page (the user submits it themselves). Discussions are
disabled on this repo, hence issues. No GitHub credentials are used or stored.
"""

from __future__ import annotations

import sqlite3
from urllib.parse import quote

from yascareer import __version__
from yascareer.updater import UPDATE_REPO, _get, _set


def _urls(stars: int | None, version: str) -> dict[str, str]:
    repo = f"https://github.com/{UPDATE_REPO}"
    s = stars or 0
    title = f"Rating: {s}/5 - YasCareer {version}"
    body = (
        f"Rating: {'★' * s}{'☆' * (5 - s)} ({s}/5)\nVersion: {version}\n\n"
        "What works well? What should be better?\n\n"
        "(Nothing else is included. Review this text before you submit.)"
    )
    return {
        "star_url": repo,
        "review_url": f"{repo}/issues/new?title={quote(title)}&body={quote(body)}",
    }


def get_rating(conn: sqlite3.Connection, version: str = __version__) -> dict:
    stars = _get(conn, "rating_stars")
    never = bool(_get(conn, "rating_prompt_never", False))
    prompted = _get(conn, "rating_prompt_version")
    rated = _get(conn, "rating_version")
    return {
        "stars": stars,
        "rated_version": rated,
        "version": version,
        "show_prompt": not never and prompted != version and rated != version,
        "prompt_never": never,
        **_urls(stars, version),
    }


def set_rating(conn: sqlite3.Connection, stars: int, version: str = __version__) -> dict:
    if isinstance(stars, bool) or not isinstance(stars, int) or not 1 <= stars <= 5:
        raise ValueError("Rating must be a whole number from 1 to 5.")
    _set(conn, "rating_stars", stars)
    _set(conn, "rating_version", version)
    _set(conn, "rating_prompt_version", version)
    return get_rating(conn, version)


def mark_prompted(
    conn: sqlite3.Connection, never: bool = False, version: str = __version__
) -> dict:
    _set(conn, "rating_prompt_version", version)
    if never:
        _set(conn, "rating_prompt_never", True)
    return get_rating(conn, version)
