"""Built-in regional and global source packs users can toggle from Sources & Queue."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from typing import Any

from yascareer.db import utc_now


@dataclass(frozen=True)
class SourcePreset:
    key: str
    name: str
    pack: str
    adapter_type: str
    description: str
    config: dict[str, Any] = field(default_factory=dict)
    rate_limit_seconds: float = 2.0


PACKS: dict[str, dict[str, Any]] = {
    "germany": {
        "label": "Germany / DACH pack",
        "countries": ["DE", "AT", "CH"],
        "description": "Bundesagentur für Arbeit (public Jobsuche) and Arbeitnow.",
    },
    "uk": {
        "label": "United Kingdom pack",
        "countries": ["UK", "GB"],
        "description": "Public UK & Europe-friendly tech feeds (Remotive Software Dev & WWR).",
    },
    "us": {
        "label": "United States pack",
        "countries": ["US"],
        "description": "Public US & Americas remote tech feeds (Remotive, WWR DevOps/Programming).",
    },
    "netherlands": {
        "label": "Netherlands pack",
        "countries": ["NL"],
        "description": "Public European & Netherlands tech feeds (Arbeitnow & Remotive EU).",
    },
    "france": {
        "label": "France pack",
        "countries": ["FR"],
        "description": "Public France & European tech feeds (Remotive & Arbeitnow EU).",
    },
    "global_remote": {
        "label": "Global remote pack",
        "countries": ["GLOBAL", "EU"],
        "description": "Public remote job feeds: Remotive and We Work Remotely.",
    },
}

COUNTRY_TO_PACK: dict[str, str] = {
    "DE": "germany",
    "AT": "germany",
    "CH": "germany",
    "UK": "uk",
    "GB": "uk",
    "US": "us",
    "USA": "us",
    "NL": "netherlands",
    "FR": "france",
    "GLOBAL": "global_remote",
    "EU": "global_remote",
}

PRESETS: tuple[SourcePreset, ...] = (
    SourcePreset(
        "de_bundesagentur_homeoffice",
        "Bundesagentur: Homeoffice (last 7 days)",
        "germany",
        "bundesagentur",
        "Official job exchange, jobs offering Homeoffice, published in the last 7 days.",
        {"homeoffice": True, "published_since_days": 7},
        rate_limit_seconds=3.0,
    ),
    SourcePreset(
        "de_bundesagentur_it_homeoffice",
        "Bundesagentur: Software, Homeoffice",
        "germany",
        "bundesagentur",
        "Official job exchange, software roles with Homeoffice, last 14 days.",
        {"was": "Software", "homeoffice": True, "published_since_days": 14},
        rate_limit_seconds=3.0,
    ),
    SourcePreset(
        "de_arbeitnow",
        "Arbeitnow",
        "germany",
        "arbeitnow",
        "Public job board API focused on Germany and visa-friendly roles.",
        {"url": "https://www.arbeitnow.com/api/job-board-api"},
    ),
    SourcePreset(
        "uk_remotive_software",
        "Remotive: Software Dev (UK/Global)",
        "uk",
        "remotive",
        "Public Remotive Software Development feed (includes UK-eligible remote roles).",
        {"url": "https://remotive.com/api/remote-jobs?category=software-dev"},
    ),
    SourcePreset(
        "uk_wwr_backend",
        "We Work Remotely: Back-End Programming",
        "uk",
        "feed",
        "Public RSS feed of remote back-end engineering roles open to UK/EU.",
        {
            "url": "https://weworkremotely.com/categories/remote-back-end-programming-jobs.rss",
            "remote_only": True,
        },
        rate_limit_seconds=5.0,
    ),
    SourcePreset(
        "us_remotive_software",
        "Remotive: Software Dev (US/Global)",
        "us",
        "remotive",
        "Public Remotive Software Development feed with US-friendly remote roles.",
        {"url": "https://remotive.com/api/remote-jobs?category=software-dev&search=US"},
    ),
    SourcePreset(
        "us_wwr_devops",
        "We Work Remotely: DevOps & Sysadmin",
        "us",
        "feed",
        "Public RSS feed of remote DevOps and platform engineering roles.",
        {
            "url": "https://weworkremotely.com/categories/remote-devops-sysadmin-jobs.rss",
            "remote_only": True,
        },
        rate_limit_seconds=5.0,
    ),
    SourcePreset(
        "nl_arbeitnow_eu",
        "Arbeitnow (EU / Netherlands friendly)",
        "netherlands",
        "arbeitnow",
        "Public European tech job board with visa-friendly and remote EU listings.",
        {"url": "https://www.arbeitnow.com/api/job-board-api?page=1"},
    ),
    SourcePreset(
        "nl_remotive_eu",
        "Remotive: Europe & Netherlands Remote",
        "netherlands",
        "remotive",
        "Public Remotive feed filtered for Europe-eligible remote roles.",
        {"url": "https://remotive.com/api/remote-jobs?search=Europe"},
    ),
    SourcePreset(
        "fr_remotive_eu",
        "Remotive: France & Europe Remote",
        "france",
        "remotive",
        "Public Remotive feed filtered for France/Europe-eligible remote roles.",
        {"url": "https://remotive.com/api/remote-jobs?search=France"},
    ),
    SourcePreset(
        "fr_wwr_fullstack",
        "We Work Remotely: Full-Stack Programming",
        "france",
        "feed",
        "Public RSS feed of remote full-stack engineering roles.",
        {
            "url": "https://weworkremotely.com/categories/remote-full-stack-programming-jobs.rss",
            "remote_only": True,
        },
        rate_limit_seconds=5.0,
    ),
    SourcePreset(
        "global_remotive",
        "Remotive (all remote jobs)",
        "global_remote",
        "remotive",
        "Public Remotive remote jobs API.",
        {"url": "https://remotive.com/api/remote-jobs"},
    ),
    SourcePreset(
        "global_wwr_programming",
        "We Work Remotely: Programming",
        "global_remote",
        "feed",
        "Public RSS feed; uses ETag / Last-Modified so unchanged feeds cost one tiny request.",
        {
            "url": "https://weworkremotely.com/categories/remote-programming-jobs.rss",
            "remote_only": True,
        },
        rate_limit_seconds=5.0,
    ),
    SourcePreset(
        "global_wwr_all",
        "We Work Remotely: All categories",
        "global_remote",
        "feed",
        "Public RSS feed of every We Work Remotely category.",
        {"url": "https://weworkremotely.com/remote-jobs.rss", "remote_only": True},
        rate_limit_seconds=5.0,
    ),
)


def default_pack_for_country(country_code: str | None) -> str:
    """Return the recommended default source pack key for a country code."""
    code = str(country_code or "").strip().upper()
    return COUNTRY_TO_PACK.get(code, "global_remote")


def _core_config(config: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in config.items() if k != "preset_key"}


def find_source_for_preset(conn: sqlite3.Connection, preset: SourcePreset) -> sqlite3.Row | None:
    """The configured source that represents ``preset`` (tagged, or an identical manual one)."""
    for row in conn.execute("SELECT * FROM sources ORDER BY id ASC").fetchall():
        try:
            config = json.loads(row["config_json"] or "{}")
        except ValueError:
            continue
        if config.get("preset_key") == preset.key:
            return row
        if row["adapter_type"] == preset.adapter_type and _core_config(config) == preset.config:
            return row
    return None


def list_packs(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    packs: list[dict[str, Any]] = []
    for key, meta in PACKS.items():
        items = []
        for preset in (p for p in PRESETS if p.pack == key):
            row = find_source_for_preset(conn, preset)
            items.append(
                {
                    "key": preset.key,
                    "name": preset.name,
                    "description": preset.description,
                    "adapter_type": preset.adapter_type,
                    "installed": row is not None,
                    "enabled": bool(row["enabled"]) if row is not None else False,
                    "source_id": row["id"] if row is not None else None,
                }
            )
        packs.append({"key": key, **meta, "presets": items})
    return packs


def set_presets_enabled(
    conn: sqlite3.Connection, *, enabled: bool, key: str | None = None, pack: str | None = None
) -> list[int]:
    """Enable/disable one preset or a whole pack; enabling installs missing sources."""
    if (key is None) == (pack is None):
        raise ValueError("Provide exactly one of 'key' or 'pack'")
    chosen = [p for p in PRESETS if (p.key == key if key else p.pack == pack)]
    if not chosen:
        raise KeyError(key or pack)
    touched: list[int] = []
    now = utc_now()
    with conn:
        for preset in chosen:
            row = find_source_for_preset(conn, preset)
            if row is None:
                if not enabled:
                    continue
                cur = conn.execute(
                    """
                    INSERT INTO sources (
                        name, adapter_type, config_json, rate_limit_seconds,
                        enabled, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        preset.name,
                        preset.adapter_type,
                        json.dumps({**preset.config, "preset_key": preset.key}),
                        preset.rate_limit_seconds,
                        now,
                        now,
                    ),
                )
                touched.append(int(cur.lastrowid))
            else:
                conn.execute(
                    "UPDATE sources SET enabled = ?, updated_at = ? WHERE id = ?",
                    (1 if enabled else 0, now, row["id"]),
                )
                touched.append(int(row["id"]))
    return touched


def apply_country_defaults(
    conn: sqlite3.Connection, country_code: str, *, include_global: bool = True
) -> dict[str, Any]:
    """Enable the default source pack for ``country_code`` (plus optional global remote pack)."""
    pack = default_pack_for_country(country_code)
    source_ids = set_presets_enabled(conn, pack=pack, enabled=True)
    packs_enabled = [pack]
    if include_global and pack != "global_remote":
        source_ids.extend(set_presets_enabled(conn, pack="global_remote", enabled=True))
        packs_enabled.append("global_remote")
    return {
        "country": str(country_code or "").strip().upper() or "GLOBAL",
        "packs_enabled": packs_enabled,
        "source_ids": source_ids,
    }
