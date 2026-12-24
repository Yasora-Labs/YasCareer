"""Built-in regional and global source packs (Germany, Switzerland, Austria & international)."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote_plus

from yascareer.cv_parser import detect_primary_stacks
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
        "label": "Germany pack (DE)",
        "countries": ["DE"],
        "description": (
            "Bundesagentur für Arbeit (IT, Java, Python, Cloud, Homeoffice), Arbeitnow, "
            "GermanTechJobs, Berlin Startup Jobs, Jobicy DE, and The Muse Berlin."
        ),
    },
    "switzerland": {
        "label": "Switzerland pack (CH)",
        "countries": ["CH"],
        "description": (
            "SwissDevJobs RSS, Jobicy Switzerland, Remotive CH/DACH, The Muse Zurich, "
            "Arbeitnow EU, and Himalayas CH/EU."
        ),
    },
    "austria": {
        "label": "Austria pack (AT)",
        "countries": ["AT"],
        "description": "Jobicy Austria, Remotive AT/DACH, and The Muse Vienna.",
    },
    "uk": {
        "label": "United Kingdom & Ireland pack",
        "countries": ["UK", "GB", "IE"],
        "description": (
            "DevITJobs UK RSS, Remotive Software Dev, WWR Back-End, Jobicy UK, and The Muse London."
        ),
    },
    "us": {
        "label": "United States pack",
        "countries": ["US"],
        "description": "Remotive US, WWR DevOps, Jobicy USA, and The Muse US.",
    },
    "canada": {
        "label": "Canada pack",
        "countries": ["CA"],
        "description": "Remotive Canada, Jobicy Canada, and The Muse Toronto.",
    },
    "netherlands": {
        "label": "Netherlands & Benelux pack",
        "countries": ["NL", "BE"],
        "description": "Arbeitnow EU, Remotive EU, Jobicy Netherlands, and The Muse Amsterdam.",
    },
    "france": {
        "label": "France pack",
        "countries": ["FR"],
        "description": "Remotive France, WWR Full-Stack, Jobicy France, and The Muse Paris.",
    },
    "nordics": {
        "label": "Nordics pack (SE, NO, DK, FI)",
        "countries": ["SE", "NO", "DK", "FI"],
        "description": "Remotive EMEA, Jobicy Europe, and Himalayas EU remote.",
    },
    "spain_portugal": {
        "label": "Spain & Portugal pack",
        "countries": ["ES", "PT"],
        "description": "Remotive Spain, Jobicy Spain, and The Muse Madrid.",
    },
    "italy": {
        "label": "Italy pack",
        "countries": ["IT"],
        "description": "Remotive Italy, Jobicy Italy, and The Muse Milan.",
    },
    "poland_cee": {
        "label": "Poland & CEE pack (PL, CZ, HU, RO)",
        "countries": ["PL", "CZ", "HU", "RO"],
        "description": "Remotive Poland/CEE and Jobicy Poland.",
    },
    "australia_nz": {
        "label": "Australia & New Zealand pack",
        "countries": ["AU", "NZ"],
        "description": "Remotive Australia/APAC and Jobicy Australia.",
    },
    "global_remote": {
        "label": "Global remote pack",
        "countries": ["GLOBAL", "EU"],
        "description": "Remotive, We Work Remotely, Himalayas, RemoteOK, and Jobicy Europe.",
    },
}

COUNTRY_TO_PACK: dict[str, str] = {
    "DE": "germany",
    "CH": "switzerland",
    "AT": "austria",
    "UK": "uk",
    "GB": "uk",
    "IE": "uk",
    "US": "us",
    "USA": "us",
    "CA": "canada",
    "NL": "netherlands",
    "BE": "netherlands",
    "FR": "france",
    "SE": "nordics",
    "NO": "nordics",
    "DK": "nordics",
    "FI": "nordics",
    "ES": "spain_portugal",
    "PT": "spain_portugal",
    "IT": "italy",
    "PL": "poland_cee",
    "CZ": "poland_cee",
    "HU": "poland_cee",
    "RO": "poland_cee",
    "AU": "australia_nz",
    "NZ": "australia_nz",
    "GLOBAL": "global_remote",
    "EU": "global_remote",
}

PRESETS: tuple[SourcePreset, ...] = (
    # ---- Germany (DE) ----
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
        "de_bundesagentur_java_homeoffice",
        "Bundesagentur: Java & JVM, Homeoffice",
        "germany",
        "bundesagentur",
        "Official job exchange, Java/Spring roles with Homeoffice, last 14 days.",
        {"was": "Java", "homeoffice": True, "published_since_days": 14},
        rate_limit_seconds=3.0,
    ),
    SourcePreset(
        "de_bundesagentur_python_homeoffice",
        "Bundesagentur: Python & Data, Homeoffice",
        "germany",
        "bundesagentur",
        "Official job exchange, Python and data roles with Homeoffice, last 14 days.",
        {"was": "Python", "homeoffice": True, "published_since_days": 14},
        rate_limit_seconds=3.0,
    ),
    SourcePreset(
        "de_bundesagentur_cloud_homeoffice",
        "Bundesagentur: Cloud & DevOps, Homeoffice",
        "germany",
        "bundesagentur",
        "Official job exchange, Cloud/DevOps/SRE roles with Homeoffice, last 14 days.",
        {"was": "DevOps", "homeoffice": True, "published_since_days": 14},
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
        "de_germantechjobs_rss",
        "GermanTechJobs (Public RSS)",
        "germany",
        "feed",
        "Public RSS feed of German software engineering jobs with transparent salaries.",
        {"url": "https://germantechjobs.de/job_feed.xml", "country": "DE"},
        rate_limit_seconds=4.0,
    ),
    SourcePreset(
        "de_berlinstartupjobs_rss",
        "Berlin Startup Jobs: Engineering (RSS)",
        "germany",
        "feed",
        "Public RSS feed of engineering roles across Berlin startups.",
        {"url": "https://berlinstartupjobs.com/engineering/feed/", "country": "DE"},
        rate_limit_seconds=4.0,
    ),
    SourcePreset(
        "de_jobicy",
        "Jobicy: Germany Remote",
        "germany",
        "jobicy",
        "Public Jobicy API filtered for Germany-eligible remote roles.",
        {"geo": "germany"},
        rate_limit_seconds=3.0,
    ),
    SourcePreset(
        "de_themuse_berlin",
        "The Muse: Berlin, Germany",
        "germany",
        "themuse",
        "Public The Muse jobs API for Berlin and Germany tech employers.",
        {"location": "Berlin, Germany", "category": "Software Engineering"},
        rate_limit_seconds=3.0,
    ),
    # ---- Switzerland (CH) ----
    SourcePreset(
        "ch_swissdevjobs_rss",
        "SwissDevJobs (Public RSS)",
        "switzerland",
        "feed",
        "Public RSS feed of Swiss software engineering jobs with transparent CHF salaries.",
        {"url": "https://swissdevjobs.ch/job_feed.xml", "country": "CH"},
        rate_limit_seconds=4.0,
    ),
    SourcePreset(
        "ch_jobicy",
        "Jobicy: Switzerland Remote",
        "switzerland",
        "jobicy",
        "Public Jobicy API filtered for Switzerland-eligible remote roles.",
        {"geo": "switzerland"},
        rate_limit_seconds=3.0,
    ),
    SourcePreset(
        "ch_remotive_ch",
        "Remotive: Switzerland & DACH Remote",
        "switzerland",
        "remotive",
        "Public Remotive API filtered for Switzerland-eligible remote roles.",
        {"url": "https://remotive.com/api/remote-jobs?search=Switzerland"},
    ),
    SourcePreset(
        "ch_themuse_zurich",
        "The Muse: Zurich, Switzerland",
        "switzerland",
        "themuse",
        "Public The Muse jobs API for Zurich and Swiss tech employers.",
        {"location": "Zurich, Switzerland", "category": "Software Engineering"},
        rate_limit_seconds=3.0,
    ),
    SourcePreset(
        "ch_himalayas_ch",
        "Himalayas: Switzerland & Europe Remote",
        "switzerland",
        "himalayas",
        "Public Himalayas API filtered for Switzerland, EU, and global remote roles.",
        {"country": "CH"},
        rate_limit_seconds=3.0,
    ),
    # ---- Austria (AT) ----
    SourcePreset(
        "at_jobicy",
        "Jobicy: Austria Remote",
        "austria",
        "jobicy",
        "Public Jobicy API filtered for Austria-eligible remote roles.",
        {"geo": "austria"},
        rate_limit_seconds=3.0,
    ),
    SourcePreset(
        "at_remotive_at",
        "Remotive: Austria & DACH Remote",
        "austria",
        "remotive",
        "Public Remotive API filtered for Austria-eligible remote roles.",
        {"url": "https://remotive.com/api/remote-jobs?search=Austria"},
    ),
    SourcePreset(
        "at_themuse_vienna",
        "The Muse: Vienna, Austria",
        "austria",
        "themuse",
        "Public The Muse jobs API for Vienna tech roles.",
        {"location": "Vienna, Austria", "category": "Software Engineering"},
        rate_limit_seconds=3.0,
    ),
    # ---- UK & Ireland ----
    SourcePreset(
        "uk_devitjobs_rss",
        "DevITJobs UK (Public RSS)",
        "uk",
        "feed",
        "Public RSS feed of UK software engineering jobs with transparent GBP salaries.",
        {"url": "https://devitjobs.uk/job_feed.xml", "country": "UK"},
        rate_limit_seconds=4.0,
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
        "uk_jobicy",
        "Jobicy: United Kingdom Remote",
        "uk",
        "jobicy",
        "Public Jobicy API filtered for UK-eligible remote roles.",
        {"geo": "uk"},
        rate_limit_seconds=3.0,
    ),
    SourcePreset(
        "uk_themuse_london",
        "The Muse: London, UK",
        "uk",
        "themuse",
        "Public The Muse jobs API for London and UK employers.",
        {"location": "London, United Kingdom", "category": "Software Engineering"},
        rate_limit_seconds=3.0,
    ),
    # ---- United States ----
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
        "us_jobicy",
        "Jobicy: USA Remote",
        "us",
        "jobicy",
        "Public Jobicy API filtered for USA remote roles.",
        {"geo": "usa"},
        rate_limit_seconds=3.0,
    ),
    SourcePreset(
        "us_themuse_us",
        "The Muse: Flexible / Remote US",
        "us",
        "themuse",
        "Public The Muse jobs API for US remote software engineering.",
        {"location": "Flexible / Remote", "category": "Software Engineering"},
        rate_limit_seconds=3.0,
    ),
    # ---- Canada ----
    SourcePreset(
        "ca_remotive_na",
        "Remotive: Canada & North America Remote",
        "canada",
        "remotive",
        "Public Remotive feed filtered for Canada/North America remote roles.",
        {"url": "https://remotive.com/api/remote-jobs?search=Canada"},
    ),
    SourcePreset(
        "ca_jobicy",
        "Jobicy: Canada Remote",
        "canada",
        "jobicy",
        "Public Jobicy API filtered for Canada remote roles.",
        {"geo": "canada"},
        rate_limit_seconds=3.0,
    ),
    SourcePreset(
        "ca_themuse_toronto",
        "The Muse: Toronto, Canada",
        "canada",
        "themuse",
        "Public The Muse jobs API for Toronto tech roles.",
        {"location": "Toronto, Canada", "category": "Software Engineering"},
        rate_limit_seconds=3.0,
    ),
    # ---- Netherlands & Benelux ----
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
        "nl_jobicy",
        "Jobicy: Netherlands Remote",
        "netherlands",
        "jobicy",
        "Public Jobicy API filtered for Netherlands remote roles.",
        {"geo": "netherlands"},
        rate_limit_seconds=3.0,
    ),
    SourcePreset(
        "nl_themuse_amsterdam",
        "The Muse: Amsterdam, Netherlands",
        "netherlands",
        "themuse",
        "Public The Muse jobs API for Amsterdam employers.",
        {"location": "Amsterdam, Netherlands", "category": "Software Engineering"},
        rate_limit_seconds=3.0,
    ),
    # ---- France ----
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
        "fr_jobicy",
        "Jobicy: France Remote",
        "france",
        "jobicy",
        "Public Jobicy API filtered for France remote roles.",
        {"geo": "france"},
        rate_limit_seconds=3.0,
    ),
    SourcePreset(
        "fr_themuse_paris",
        "The Muse: Paris, France",
        "france",
        "themuse",
        "Public The Muse jobs API for Paris tech employers.",
        {"location": "Paris, France", "category": "Software Engineering"},
        rate_limit_seconds=3.0,
    ),
    # ---- Nordics ----
    SourcePreset(
        "nordics_remotive_eu",
        "Remotive: Nordics & EMEA Remote",
        "nordics",
        "remotive",
        "Public Remotive feed filtered for EMEA/Nordics remote engineering roles.",
        {"url": "https://remotive.com/api/remote-jobs?search=EMEA"},
    ),
    SourcePreset(
        "nordics_jobicy_eu",
        "Jobicy: Europe & Nordics Remote",
        "nordics",
        "jobicy",
        "Public Jobicy API filtered for Europe-eligible remote roles.",
        {"geo": "europe"},
        rate_limit_seconds=3.0,
    ),
    # ---- Spain & Portugal ----
    SourcePreset(
        "iberia_remotive_es",
        "Remotive: Spain, Portugal & Europe Remote",
        "spain_portugal",
        "remotive",
        "Public Remotive feed filtered for Spain/Europe remote roles.",
        {"url": "https://remotive.com/api/remote-jobs?search=Spain"},
    ),
    SourcePreset(
        "iberia_jobicy_es",
        "Jobicy: Spain Remote",
        "spain_portugal",
        "jobicy",
        "Public Jobicy API filtered for Spain remote roles.",
        {"geo": "spain"},
        rate_limit_seconds=3.0,
    ),
    SourcePreset(
        "iberia_themuse_madrid",
        "The Muse: Madrid, Spain",
        "spain_portugal",
        "themuse",
        "Public The Muse jobs API for Madrid tech roles.",
        {"location": "Madrid, Spain", "category": "Software Engineering"},
        rate_limit_seconds=3.0,
    ),
    # ---- Italy ----
    SourcePreset(
        "it_remotive_eu",
        "Remotive: Italy & Europe Remote",
        "italy",
        "remotive",
        "Public Remotive feed filtered for Italy/Europe remote roles.",
        {"url": "https://remotive.com/api/remote-jobs?search=Italy"},
    ),
    SourcePreset(
        "it_jobicy_it",
        "Jobicy: Italy Remote",
        "italy",
        "jobicy",
        "Public Jobicy API filtered for Italy remote roles.",
        {"geo": "italy"},
        rate_limit_seconds=3.0,
    ),
    SourcePreset(
        "it_themuse_milan",
        "The Muse: Milan, Italy",
        "italy",
        "themuse",
        "Public The Muse jobs API for Milan tech roles.",
        {"location": "Milan, Italy", "category": "Software Engineering"},
        rate_limit_seconds=3.0,
    ),
    # ---- Poland & CEE ----
    SourcePreset(
        "cee_remotive_pl",
        "Remotive: Poland & CEE Remote",
        "poland_cee",
        "remotive",
        "Public Remotive feed filtered for Poland/CEE remote roles.",
        {"url": "https://remotive.com/api/remote-jobs?search=Poland"},
    ),
    SourcePreset(
        "cee_jobicy_pl",
        "Jobicy: Poland Remote",
        "poland_cee",
        "jobicy",
        "Public Jobicy API filtered for Poland remote roles.",
        {"geo": "poland"},
        rate_limit_seconds=3.0,
    ),
    # ---- Australia & NZ ----
    SourcePreset(
        "apac_remotive_au",
        "Remotive: Australia & APAC Remote",
        "australia_nz",
        "remotive",
        "Public Remotive feed filtered for Australia/APAC remote roles.",
        {"url": "https://remotive.com/api/remote-jobs?search=Australia"},
    ),
    SourcePreset(
        "apac_jobicy_au",
        "Jobicy: Australia Remote",
        "australia_nz",
        "jobicy",
        "Public Jobicy API filtered for Australia remote roles.",
        {"geo": "australia"},
        rate_limit_seconds=3.0,
    ),
    # ---- Global Remote ----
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
    SourcePreset(
        "global_himalayas",
        "Himalayas (Global Remote)",
        "global_remote",
        "himalayas",
        "Public Himalayas API with exact opening timestamps and salary ranges.",
        {},
        rate_limit_seconds=3.0,
    ),
    SourcePreset(
        "global_remoteok",
        "RemoteOK (Global Remote Tech)",
        "global_remote",
        "remoteok",
        "Public RemoteOK API with exact opening timestamps, tags, and salaries.",
        {},
        rate_limit_seconds=4.0,
    ),
    SourcePreset(
        "global_jobicy_eu",
        "Jobicy: Europe Remote",
        "global_remote",
        "jobicy",
        "Public Jobicy API for Europe-wide remote engineering roles.",
        {"geo": "europe"},
        rate_limit_seconds=3.0,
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


def apply_profile_source_defaults(
    conn: sqlite3.Connection,
    *,
    country_code: str,
    skills: list[str],
    include_global: bool = True,
) -> dict[str, Any]:
    """Enable country pack AND auto-configure stack-specific public feeds from user skills."""
    base = apply_country_defaults(conn, country_code, include_global=include_global)
    stacks = detect_primary_stacks(skills, max_stacks=2)
    stack_sources: list[dict[str, Any]] = []
    country_upper = str(country_code or "").strip().upper()
    now = utc_now()

    with conn:
        for st in stacks:
            term = str(st["search_term"])
            if country_upper == "DE":
                adapter_type = "bundesagentur"
                name = f"Bundesagentur: {term} (Auto stack)"
                cfg = {"was": term, "homeoffice": True, "published_since_days": 14}
                rate = 3.0
            elif country_upper == "CH":
                adapter_type = "jobicy"
                name = f"Jobicy Switzerland: {term} (Auto stack)"
                cfg = {"geo": "switzerland", "tag": term.lower()}
                rate = 3.0
            else:
                adapter_type = "remotive"
                name = f"Remotive: {term} (Auto stack)"
                cfg = {"url": f"https://remotive.com/api/remote-jobs?search={quote_plus(term)}"}
                rate = 2.0

            existing = conn.execute(
                "SELECT id FROM sources WHERE adapter_type = ? AND name = ? LIMIT 1",
                (adapter_type, name),
            ).fetchone()
            if existing is not None:
                sid = int(existing["id"])
                conn.execute(
                    "UPDATE sources SET enabled = 1, updated_at = ? WHERE id = ?",
                    (now, sid),
                )
            else:
                cur = conn.execute(
                    """
                    INSERT INTO sources (
                        name, adapter_type, config_json, rate_limit_seconds,
                        enabled, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, 1, ?, ?)
                    """,
                    (name, adapter_type, json.dumps(cfg), rate, now, now),
                )
                sid = int(cur.lastrowid)
            if sid not in base["source_ids"]:
                base["source_ids"].append(sid)
            stack_sources.append({"source_id": sid, "name": name, "stack": st["stack"]})

    return {
        **base,
        "detected_stacks": stacks,
        "stack_sources": stack_sources,
    }
