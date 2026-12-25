"""Regional, company-ATS, public-API, and optional API-key job adapters.

Supports: Bundesagentur, RSS/Atom feeds, Personio, Lever, JSON-LD, Ashby, SmartRecruiters,
Workable, Jobicy, Himalayas, RemoteOK, The Muse, and optional API-key adapters (Adzuna, Jooble).

All adapters read public, documented endpoints or pages that robots.txt allows. Parsers are
pure functions over already-fetched payloads so they are testable with offline fixtures.
"""

from __future__ import annotations

import json
import os
import re
import xml.etree.ElementTree as ET
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from typing import Any
from urllib.parse import quote, urlencode, urlparse

import httpx

from yascareer.adapters import (
    _USER_AGENT,
    BUNDESAGENTUR_ENDPOINT,
    BlockedSourceError,
    DomainRateLimiter,
    FeedFormatError,
    NormalizedJob,
    RateLimitedError,
    _infer_country,
    _infer_languages,
    _infer_travel,
    _infer_work_model,
    _public_source_url,
    _strip_html,
    canonicalize_url,
    compute_dedupe_key,
    normalize_posted_at,
)
from yascareer.db import utc_now
from yascareer.netguard import check_url_literal, robots_allowed

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$", re.IGNORECASE)
_MAX_BA_PAGE_SIZE = 100
_ADZUNA_COUNTRIES = frozenset({"de", "gb", "us", "nl", "fr", "at", "ch", "ca", "au"})


# ----------------------------------------------------------------------------- helpers


def company_from_slug(slug: str) -> str:
    """Readable company name from an ATS slug ("acme-labs" -> "Acme Labs")."""
    return " ".join(part.capitalize() for part in re.split(r"[-_]+", slug) if part) or slug


def _config_company(config: dict[str, Any], fallback: str) -> str:
    return str(config.get("company_name") or "").strip() or fallback


def _iso_from_ms(value: Any) -> str | None:
    try:
        return (
            datetime.fromtimestamp(int(value) / 1000, tz=timezone.utc)
            .replace(microsecond=0)
            .isoformat()
        )
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _iso_from_http_date(value: str | None) -> str | None:
    if not value:
        return None
    try:
        parsed = parsedate_to_datetime(value.strip())
    except (TypeError, ValueError):
        return value.strip() or None  # Atom already uses ISO-8601
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def _slug(config: dict[str, Any], key: str, what: str) -> str:
    value = str(config.get(key) or "").strip()
    if not value or not _SLUG_RE.match(value):
        raise ValueError(f"{what} adapter requires a valid {key}")
    return value


def _build_job(
    *,
    external_id: str,
    url: str,
    title: str,
    company: str,
    location: str,
    description: str,
    work_model: str,
    posted_at: str | None,
    country: str | None = None,
    languages: list[str] | None = None,
    requirements: list[str] | None = None,
    seniority: str = "unknown",
    salary: tuple[int | None, int | None, str | None] = (None, None, None),
) -> NormalizedJob:
    return NormalizedJob(
        external_id=external_id,
        canonical_url=canonicalize_url(url),
        dedupe_key=compute_dedupe_key(company, title, location),
        title=title,
        company=company,
        location=location,
        country=country if country is not None else _infer_country(location),
        work_model=work_model,
        travel_required=_infer_travel(description),
        languages=languages or _infer_languages(f"{title} {description}"),
        seniority=seniority,
        salary_min=salary[0],
        salary_max=salary[1],
        salary_currency=salary[2],
        description=description[:8000],
        requirements=requirements or [],
        posted_at=normalize_posted_at(posted_at) or utc_now(),
    )


# ----------------------------------------------------------------------------- URLs


def _int_in(config: dict[str, Any], key: str, low: int, high: int) -> int | None:
    raw = config.get(key)
    if raw in (None, ""):
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{key} must be a whole number") from exc
    if not low <= value <= high:
        raise ValueError(f"{key} must be between {low} and {high}")
    return value


def resolve_url(adapter_type: str, config: dict[str, Any], *, limit: int | None = None) -> str:
    """Validated target URL for a regional/ATS/API adapter."""
    if adapter_type == "bundesagentur":
        params: dict[str, Any] = {"angebotsart": 1, "page": 1}
        for key, param in (("was", "was"), ("wo", "wo")):
            value = str(config.get(key) or "").strip()
            if len(value) > 100:
                raise ValueError(f"{key} is too long")
            if value:
                params[param] = value
        radius = _int_in(config, "umkreis", 0, 200)
        if radius is not None and "wo" in params:
            params["umkreis"] = radius
        if config.get("homeoffice"):
            params["arbeitszeit"] = "ho"
        recency = _int_in(config, "published_since_days", 0, 100)
        if recency is not None:
            params["veroeffentlichtseit"] = recency
        size = limit if limit is not None else _int_in(config, "size", 1, 100) or 25
        params["size"] = max(1, min(int(size), _MAX_BA_PAGE_SIZE))
        return f"{BUNDESAGENTUR_ENDPOINT}?{urlencode(params)}"
    if adapter_type == "feed":
        raw = str(config.get("url") or "").strip()
        if not raw:
            raise ValueError("Feed adapter requires a feed url")
        return _public_source_url(raw)
    if adapter_type == "personio":
        slug = _slug(config, "company", "Personio").lower()
        domain = str(config.get("domain") or "de").lower()
        if domain not in ("de", "com"):
            raise ValueError("Personio domain must be 'de' or 'com'")
        return f"https://{slug}.jobs.personio.{domain}/xml"
    if adapter_type == "lever":
        slug = _slug(config, "company", "Lever")
        host = (
            "api.eu.lever.co" if str(config.get("region") or "").lower() == "eu" else "api.lever.co"
        )
        return f"https://{host}/v0/postings/{quote(slug)}?mode=json"
    if adapter_type == "ashby":
        slug = _slug(config, "company", "Ashby")
        return f"https://api.ashbyhq.com/posting-api/job-board/{quote(slug)}"
    if adapter_type == "smartrecruiters":
        slug = _slug(config, "company", "SmartRecruiters")
        size = max(1, min(int(limit or 50), 100))
        return f"https://api.smartrecruiters.com/v1/companies/{quote(slug)}/postings?limit={size}"
    if adapter_type == "workable":
        slug = _slug(config, "company", "Workable")
        return f"https://apply.workable.com/api/v1/widget/accounts/{quote(slug)}"
    if adapter_type == "jobicy":
        count = max(1, min(int(limit or 50), 50))
        params = {"count": count}
        for key in ("geo", "industry", "tag"):
            val = str(config.get(key) or "").strip()
            if val:
                params[key] = val[:60]
        return f"https://jobicy.com/api/v2/remote-jobs?{urlencode(params)}"
    if adapter_type == "himalayas":
        size = max(1, min(int(limit or 50), 100))
        params = {"limit": size}
        return f"https://himalayas.app/jobs/api?{urlencode(params)}"
    if adapter_type == "remoteok":
        return "https://remoteok.com/api"
    if adapter_type == "themuse":
        params = {"page": 1}
        loc = str(config.get("location") or "").strip()
        cat = str(config.get("category") or "").strip()
        if loc:
            params["location"] = loc[:100]
        if cat:
            params["category"] = cat[:100]
        return f"https://www.themuse.com/api/public/jobs?{urlencode(params)}"
    if adapter_type == "adzuna":
        country = str(config.get("country") or "de").strip().lower()
        if country == "uk":
            country = "gb"
        if country not in _ADZUNA_COUNTRIES:
            raise ValueError(f"Adzuna country must be one of {sorted(_ADZUNA_COUNTRIES)}")
        app_id = str(config.get("app_id") or os.environ.get("ADZUNA_APP_ID") or "").strip()
        app_key = str(config.get("app_key") or os.environ.get("ADZUNA_APP_KEY") or "").strip()
        if not app_id or not app_key:
            raise ValueError(
                "Adzuna adapter requires app_id and app_key (in source config or "
                "ADZUNA_APP_ID / ADZUNA_APP_KEY env vars)"
            )
        size = max(1, min(int(limit or 25), 50))
        params = {
            "app_id": app_id,
            "app_key": app_key,
            "results_per_page": size,
            "content-type": "application/json",
        }
        what = str(config.get("what") or "").strip()
        where = str(config.get("where") or "").strip()
        if what:
            params["what"] = what[:100]
        if where:
            params["where"] = where[:100]
        return f"https://api.adzuna.com/v1/api/jobs/{country}/search/1?{urlencode(params)}"
    if adapter_type == "jooble":
        api_key = str(config.get("api_key") or os.environ.get("JOOBLE_API_KEY") or "").strip()
        if not api_key or not re.match(r"^[a-zA-Z0-9_-]{4,128}$", api_key):
            raise ValueError(
                "Jooble adapter requires a valid api_key (in source config or JOOBLE_API_KEY)"
            )
        return f"https://jooble.org/api/{quote(api_key)}"
    if adapter_type == "jsonld":
        raw = str(config.get("url") or "").strip()
        if not raw:
            raise ValueError("JSON-LD adapter requires a careers page url")
        return _public_source_url(raw)
    raise BlockedSourceError(f"Unsupported or unauthorized adapter: {adapter_type}")


# ----------------------------------------------------------------------------- Bundesagentur


def parse_bundesagentur_payload(
    payload: Any, config: dict[str, Any], limit: int = 50
) -> list[NormalizedJob]:
    """Normalize a Jobsuche v6 (``ergebnisliste``) or legacy v4 (``stellenangebote``) response."""
    if not isinstance(payload, dict):
        raise FeedFormatError("Bundesagentur response has an unexpected shape")
    homeoffice = bool(config.get("homeoffice"))
    raw_items = payload.get("ergebnisliste")
    if raw_items is None:
        raw_items = payload.get("stellenangebote")
    if not isinstance(raw_items, list):
        return []
    results: list[NormalizedJob] = []
    for item in raw_items[:limit]:
        if not isinstance(item, dict):
            continue
        refnr = str(item.get("referenznummer") or item.get("refnr") or "").strip()
        if not refnr:
            continue
        title = str(
            item.get("stellenangebotsTitel")
            or item.get("titel")
            or item.get("hauptberuf")
            or item.get("beruf")
            or "Untitled"
        ).strip()
        employer = str(item.get("firma") or item.get("arbeitgeber") or "Unknown").strip()
        place = item.get("arbeitsort") or {}
        if not isinstance(place, dict) or not place:
            locs = item.get("stellenlokationen") or []
            if isinstance(locs, list) and locs and isinstance(locs[0], dict):
                addr = locs[0].get("adresse")
                if isinstance(addr, dict):
                    place = addr
        city = str(place.get("ort") or "").strip() if isinstance(place, dict) else ""
        region = str(place.get("region") or "").strip() if isinstance(place, dict) else ""
        location = ", ".join(part for part in (city, region) if part)
        profession = str(item.get("hauptberuf") or item.get("beruf") or "").strip()
        raw_roles = item.get("alleBerufe")
        if not isinstance(raw_roles, list):
            raw_roles = item.get("weitereBerufe")
        all_roles = (
            [str(r).strip() for r in raw_roles if str(r).strip()]
            if isinstance(raw_roles, list)
            else []
        )
        desc_parts = [title]
        if profession and profession != title:
            desc_parts.append(profession)
        for role in all_roles:
            if role not in desc_parts:
                desc_parts.append(role)
        description = ". ".join(desc_parts).strip(" .")
        work_model = _infer_work_model(None, location, title)
        if work_model == "unknown" and homeoffice:
            work_model = "hybrid"
        pub_window = item.get("veroeffentlichungszeitraum") or {}
        posted_raw = (
            item.get("datumErsteVeroeffentlichung")
            or (pub_window.get("von") if isinstance(pub_window, dict) else None)
            or item.get("aktuelleVeroeffentlichungsdatum")
            or item.get("aenderungsdatum")
            or item.get("eintrittsdatum")
            or ""
        )
        reqs: list[str] = []
        for raw_req in [profession, *all_roles]:
            norm_req = raw_req.lower()
            if norm_req and norm_req not in reqs:
                reqs.append(norm_req)
        results.append(
            _build_job(
                external_id=refnr,
                url=f"https://www.arbeitsagentur.de/jobsuche/jobdetail/{quote(refnr)}",
                title=title,
                company=employer,
                location=location,
                description=description,
                work_model=work_model,
                posted_at=str(posted_raw) or None,
                country="DE",
                languages=["de"],
                requirements=reqs,
            )
        )
    return results


# ----------------------------------------------------------------------------- Lever


def parse_lever_payload(
    payload: Any, config: dict[str, Any], limit: int = 50
) -> list[NormalizedJob]:
    """Normalize the public Lever postings API (a JSON list)."""
    if isinstance(payload, dict):
        raise FeedFormatError(f"Lever: {payload.get('error') or 'unexpected response'}")
    if not isinstance(payload, list):
        raise FeedFormatError("Lever response has an unexpected shape")
    slug = str(config.get("company") or "").strip()
    company = _config_company(config, company_from_slug(slug))
    workplace_map = {"remote": "remote", "hybrid": "hybrid", "on-site": "onsite"}
    results: list[NormalizedJob] = []
    for item in payload[:limit]:
        raw_url = item.get("hostedUrl") or ""
        if not raw_url:
            continue
        cats = item.get("categories") or {}
        location = str(cats.get("location") or "").strip()
        if not location and cats.get("allLocations"):
            location = ", ".join(str(x) for x in cats["allLocations"])
        parts = [
            str(item.get("descriptionPlain") or _strip_html(str(item.get("description") or "")))
        ]
        for block in item.get("lists") or []:
            parts.append(f"{block.get('text', '')}: {_strip_html(str(block.get('content') or ''))}")
        description = "\n".join(p for p in parts if p.strip())
        work_model = workplace_map.get(
            str(item.get("workplaceType") or "").lower(),
            _infer_work_model(None, location, description),
        )
        salary = item.get("salaryRange") or {}
        results.append(
            _build_job(
                external_id=str(item.get("id") or raw_url),
                url=raw_url,
                title=str(item.get("text") or "Untitled").strip(),
                company=company,
                location=location,
                description=description,
                work_model=work_model,
                posted_at=_iso_from_ms(item.get("createdAt")),
                country=str(item.get("country") or "").upper() or None,
                requirements=[str(cats["team"]).lower()] if cats.get("team") else [],
                salary=(
                    salary.get("min") if isinstance(salary.get("min"), int) else None,
                    salary.get("max") if isinstance(salary.get("max"), int) else None,
                    salary.get("currency"),
                ),
            )
        )
    return results


# ----------------------------------------------------------------------------- Ashby


def parse_ashby_payload(
    payload: Any, config: dict[str, Any], limit: int = 50
) -> list[NormalizedJob]:
    """Normalize the public Ashby job board JSON API (``jobs`` list)."""
    if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
        raise FeedFormatError("Ashby response has an unexpected shape")
    slug = str(config.get("company") or "").strip()
    company = _config_company(config, company_from_slug(slug))
    workplace_map = {"remote": "remote", "hybrid": "hybrid", "onsite": "onsite"}
    results: list[NormalizedJob] = []
    for item in payload["jobs"][:limit]:
        raw_url = str(item.get("jobUrl") or item.get("applyUrl") or "").strip()
        if not raw_url:
            continue
        title = str(item.get("title") or "Untitled").strip()
        location = str(item.get("location") or "").strip()
        raw_html = unescape(str(item.get("descriptionHtml") or ""))
        desc = str(item.get("descriptionPlain") or _strip_html(raw_html)).strip()
        is_remote = item.get("isRemote")
        wt = str(item.get("workplaceType") or "").strip().lower()
        work_model = workplace_map.get(
            wt,
            _infer_work_model(bool(is_remote) if is_remote is not None else None, location, desc),
        )
        dept = str(item.get("department") or "").strip().lower()
        results.append(
            _build_job(
                external_id=str(item.get("id") or raw_url),
                url=raw_url,
                title=title,
                company=company,
                location=location,
                description=desc,
                work_model=work_model,
                posted_at=str(item.get("publishedAt") or "") or None,
                requirements=[dept] if dept else [],
            )
        )
    return results


# ----------------------------------------------------------------------------- SmartRecruiters


def parse_smartrecruiters_payload(
    payload: Any, config: dict[str, Any], limit: int = 50
) -> list[NormalizedJob]:
    """Normalize the public SmartRecruiters postings JSON API (``content`` list)."""
    if not isinstance(payload, dict) or not isinstance(payload.get("content"), list):
        raise FeedFormatError("SmartRecruiters response has an unexpected shape")
    slug = str(config.get("company") or "").strip()
    fallback_company = _config_company(config, company_from_slug(slug))
    results: list[NormalizedJob] = []
    for item in payload["content"][:limit]:
        pid = str(item.get("id") or "").strip()
        raw_url = str(item.get("ref") or "").strip()
        if pid:
            raw_url = f"https://jobs.smartrecruiters.com/{quote(slug)}/{quote(pid)}"
        if not raw_url:
            continue
        title = str(item.get("name") or "Untitled").strip()
        comp_obj = item.get("company") or {}
        company = (
            str(comp_obj.get("name") or "").strip() if isinstance(comp_obj, dict) else ""
        ) or fallback_company
        loc_obj = item.get("location") or {}
        city = str(loc_obj.get("city") or "").strip() if isinstance(loc_obj, dict) else ""
        country_code = (
            str(loc_obj.get("country") or "").strip().upper() if isinstance(loc_obj, dict) else ""
        )
        remote_flag = bool(loc_obj.get("remote")) if isinstance(loc_obj, dict) else None
        location = ", ".join(p for p in (city, country_code) if p)
        dept_obj = item.get("department")
        dept = dept_obj.get("label") if isinstance(dept_obj, dict) else ""
        exp_obj = item.get("experienceLevel")
        exp = exp_obj.get("label") if isinstance(exp_obj, dict) else ""
        desc_parts = [title, str(dept or ""), str(exp or "")]
        description = " · ".join(p for p in desc_parts if p)
        results.append(
            _build_job(
                external_id=pid or raw_url,
                url=raw_url,
                title=title,
                company=company,
                location=location,
                description=description,
                work_model=_infer_work_model(remote_flag, location, description),
                posted_at=str(item.get("releasedDate") or "") or None,
                country=country_code or None,
                requirements=[str(dept).lower()] if dept else [],
            )
        )
    return results


# ----------------------------------------------------------------------------- Workable


def parse_workable_payload(
    payload: Any, config: dict[str, Any], limit: int = 50
) -> list[NormalizedJob]:
    """Normalize the public Workable widget JSON API (``jobs`` list)."""
    if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
        raise FeedFormatError("Workable response has an unexpected shape")
    slug = str(config.get("company") or "").strip()
    company = _config_company(config, str(payload.get("name") or company_from_slug(slug)).strip())
    results: list[NormalizedJob] = []
    for item in payload["jobs"][:limit]:
        raw_url = str(item.get("url") or item.get("application_url") or "").strip()
        if not raw_url:
            continue
        title = str(item.get("title") or "Untitled").strip()
        city = str(item.get("city") or "").strip()
        country_name = str(item.get("country") or "").strip()
        location = ", ".join(p for p in (city, country_name) if p)
        telecommuting = bool(item.get("telecommuting"))
        dept = str(item.get("department") or "").strip()
        desc = _strip_html(str(item.get("description") or f"{title} {dept}".strip()))
        results.append(
            _build_job(
                external_id=str(item.get("shortcode") or raw_url),
                url=raw_url,
                title=title,
                company=company,
                location=location or ("Remote" if telecommuting else ""),
                description=desc,
                work_model=_infer_work_model(True if telecommuting else None, location, desc),
                posted_at=str(item.get("published_on") or "") or None,
                requirements=[dept.lower()] if dept else [],
            )
        )
    return results


# ----------------------------------------------------------------- Jobicy (public API)


def parse_jobicy_payload(
    payload: Any, config: dict[str, Any], limit: int = 50
) -> list[NormalizedJob]:
    """Normalize Jobicy v2 public remote jobs API (``jobs`` list)."""
    if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
        raise FeedFormatError("Jobicy response has an unexpected shape")
    geo_hint = str(config.get("geo") or "").strip()
    results: list[NormalizedJob] = []
    for item in payload["jobs"][:limit]:
        raw_url = str(item.get("url") or "").strip()
        if not raw_url:
            continue
        title = unescape(str(item.get("jobTitle") or "Untitled")).strip()
        company = unescape(str(item.get("companyName") or "Unknown")).strip()
        location = str(item.get("jobGeo") or geo_hint or "Remote").strip()
        raw_desc = str(item.get("jobDescription") or item.get("jobExcerpt") or "")
        desc = _strip_html(unescape(raw_desc))
        industries = item.get("jobIndustry") or []
        reqs = [
            unescape(str(x)).strip().lower()
            for x in (industries if isinstance(industries, list) else [industries])
            if str(x).strip()
        ]
        raw_min = item.get("annualSalaryMin")
        raw_max = item.get("annualSalaryMax")
        sal_min = int(raw_min) if isinstance(raw_min, (int, float)) and raw_min > 0 else None
        sal_max = int(raw_max) if isinstance(raw_max, (int, float)) and raw_max > 0 else None
        currency = str(item.get("salaryCurrency") or "").strip().upper() or None
        results.append(
            _build_job(
                external_id=str(item.get("id") or raw_url),
                url=raw_url,
                title=title,
                company=company,
                location=location,
                description=desc,
                work_model="remote",
                posted_at=str(item.get("pubDate") or "") or None,
                country=_infer_country(location) or _infer_country(geo_hint) or "GLOBAL",
                requirements=reqs,
                salary=(sal_min, sal_max, currency if (sal_min or sal_max) else None),
            )
        )
    return results


# ----------------------------------------------------------------- Himalayas (public API)


def parse_himalayas_payload(
    payload: Any, config: dict[str, Any], limit: int = 50
) -> list[NormalizedJob]:
    """Normalize Himalayas public remote jobs JSON API (``jobs`` list)."""
    if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
        raise FeedFormatError("Himalayas response has an unexpected shape")
    country_filter = str(config.get("country") or "").strip().upper()
    results: list[NormalizedJob] = []
    for item in payload["jobs"]:
        if len(results) >= limit:
            break
        raw_url = str(item.get("applicationLink") or item.get("guid") or "").strip()
        if not raw_url:
            continue
        title = unescape(str(item.get("title") or "Untitled")).strip()
        company = unescape(str(item.get("companyName") or "Unknown")).strip()
        loc_list = item.get("locationRestrictions") or []
        clean_locs = [str(x).strip() for x in loc_list if str(x).strip()] if isinstance(
            loc_list, list
        ) else []
        location = ", ".join(clean_locs) if clean_locs else "Worldwide"
        inferred_codes = [_infer_country(loc) for loc in clean_locs if _infer_country(loc)]
        if not inferred_codes:
            inferred_codes = [_infer_country(location) or "GLOBAL"]
        if country_filter:
            if country_filter in inferred_codes:
                country = country_filter
            elif any(code in ("GLOBAL", "EU") for code in inferred_codes):
                country = inferred_codes[0]
            else:
                continue
        else:
            country = inferred_codes[0]
        desc = _strip_html(unescape(str(item.get("description") or item.get("excerpt") or "")))
        cats = [
            str(c).strip().lower()
            for c in (item.get("categories") or [])
            if str(c).strip()
        ]
        raw_min = item.get("minSalary")
        raw_max = item.get("maxSalary")
        sal_min = int(raw_min) if isinstance(raw_min, (int, float)) and raw_min > 0 else None
        sal_max = int(raw_max) if isinstance(raw_max, (int, float)) and raw_max > 0 else None
        currency = str(item.get("currency") or "").strip().upper() or None
        results.append(
            _build_job(
                external_id=str(item.get("guid") or raw_url),
                url=raw_url,
                title=title,
                company=company,
                location=location,
                description=desc,
                work_model="remote",
                posted_at=item.get("pubDate"),
                country=country,
                requirements=cats,
                salary=(sal_min, sal_max, currency if (sal_min or sal_max) else None),
            )
        )
    return results


# ----------------------------------------------------------------- RemoteOK (public API)


def parse_remoteok_payload(
    payload: Any, config: dict[str, Any], limit: int = 50
) -> list[NormalizedJob]:
    """Normalize RemoteOK public JSON API (list whose first element is legal metadata)."""
    if not isinstance(payload, list):
        raise FeedFormatError("RemoteOK response has an unexpected shape")
    results: list[NormalizedJob] = []
    for item in payload:
        if len(results) >= limit:
            break
        if not isinstance(item, dict) or not item.get("position"):
            continue
        raw_url = str(item.get("url") or item.get("apply_url") or "").strip()
        if not raw_url:
            continue
        title = unescape(str(item.get("position") or "Untitled")).strip()
        company = unescape(str(item.get("company") or "Unknown")).strip()
        location = str(item.get("location") or "Worldwide").strip() or "Worldwide"
        desc = _strip_html(unescape(str(item.get("description") or "")))
        tags = [str(t).strip().lower() for t in (item.get("tags") or []) if str(t).strip()]
        raw_min = item.get("salary_min")
        raw_max = item.get("salary_max")
        sal_min = int(raw_min) if isinstance(raw_min, (int, float)) and raw_min > 0 else None
        sal_max = int(raw_max) if isinstance(raw_max, (int, float)) and raw_max > 0 else None
        results.append(
            _build_job(
                external_id=str(item.get("id") or item.get("slug") or raw_url),
                url=raw_url,
                title=title,
                company=company,
                location=location,
                description=desc,
                work_model="remote",
                posted_at=item.get("date") or item.get("epoch"),
                country=_infer_country(location) or "GLOBAL",
                requirements=tags,
                salary=(sal_min, sal_max, "USD" if (sal_min or sal_max) else None),
            )
        )
    return results


# ----------------------------------------------------------------- The Muse (public API)


def parse_themuse_payload(
    payload: Any, config: dict[str, Any], limit: int = 50
) -> list[NormalizedJob]:
    """Normalize The Muse public jobs API (``results`` list)."""
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        raise FeedFormatError("The Muse response has an unexpected shape")
    loc_hint = str(config.get("location") or "").strip()
    results: list[NormalizedJob] = []
    for item in payload["results"][:limit]:
        refs = item.get("refs") or {}
        raw_url = str(refs.get("landing_page") or "").strip() if isinstance(refs, dict) else ""
        if not raw_url:
            continue
        title = unescape(str(item.get("name") or "Untitled")).strip()
        comp_obj = item.get("company") or {}
        company = (
            unescape(str(comp_obj.get("name") or "")).strip() if isinstance(comp_obj, dict) else ""
        ) or "Unknown"
        locs = [
            str(loc.get("name") or "").strip()
            for loc in (item.get("locations") or [])
            if isinstance(loc, dict) and str(loc.get("name") or "").strip()
        ]
        location = ", ".join(locs[:3]) or loc_hint
        desc = _strip_html(unescape(str(item.get("contents") or "")))
        cats = [
            str(c.get("name") or "").strip().lower()
            for c in (item.get("categories") or [])
            if isinstance(c, dict) and str(c.get("name") or "").strip()
        ]
        results.append(
            _build_job(
                external_id=str(item.get("id") or raw_url),
                url=raw_url,
                title=title,
                company=company,
                location=location,
                description=desc,
                work_model=_infer_work_model(None, location, f"{title} {desc}"),
                posted_at=str(item.get("publication_date") or "") or None,
                country=_infer_country(location) or _infer_country(loc_hint) or "",
                requirements=cats,
            )
        )
    return results


# ----------------------------------------------------------------- Adzuna (optional API key)


def parse_adzuna_payload(
    payload: Any, config: dict[str, Any], limit: int = 50
) -> list[NormalizedJob]:
    """Normalize an Adzuna Jobs API search response (``results`` list)."""
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        raise FeedFormatError("Adzuna response has an unexpected shape")
    raw_country = str(config.get("country") or "de").strip().upper()
    country_code = "UK" if raw_country == "GB" else raw_country
    currency_map = {
        "DE": "EUR",
        "NL": "EUR",
        "FR": "EUR",
        "AT": "EUR",
        "UK": "GBP",
        "US": "USD",
        "CH": "CHF",
    }
    currency = currency_map.get(country_code, "EUR")
    results: list[NormalizedJob] = []
    for item in payload["results"][:limit]:
        raw_url = str(item.get("redirect_url") or "").strip()
        if not raw_url:
            continue
        title = _strip_html(str(item.get("title") or "Untitled"))
        comp_obj = item.get("company") or {}
        company = (
            str(comp_obj.get("display_name") or "").strip() if isinstance(comp_obj, dict) else ""
        ) or "Unknown"
        loc_obj = item.get("location") or {}
        location = (
            str(loc_obj.get("display_name") or "").strip() if isinstance(loc_obj, dict) else ""
        )
        desc = _strip_html(str(item.get("description") or ""))
        raw_min = item.get("salary_min")
        raw_max = item.get("salary_max")
        sal_min = int(raw_min) if isinstance(raw_min, (int, float)) else None
        sal_max = int(raw_max) if isinstance(raw_max, (int, float)) else None
        cat_obj = item.get("category")
        cat = cat_obj.get("label") if isinstance(cat_obj, dict) else ""
        results.append(
            _build_job(
                external_id=str(item.get("id") or raw_url),
                url=raw_url,
                title=title,
                company=company,
                location=location,
                description=desc,
                work_model=_infer_work_model(None, location, f"{title} {desc}"),
                posted_at=str(item.get("created") or "") or None,
                country=country_code,
                requirements=[str(cat).lower()] if cat else [],
                salary=(sal_min, sal_max, currency if (sal_min or sal_max) else None),
            )
        )
    return results


# ----------------------------------------------------------------- Jooble (optional API key)


def parse_jooble_payload(
    payload: Any, config: dict[str, Any], limit: int = 50
) -> list[NormalizedJob]:
    """Normalize a Jooble API response (``jobs`` list)."""
    if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
        raise FeedFormatError("Jooble response has an unexpected shape")
    default_country = str(config.get("country") or "").strip().upper() or None
    results: list[NormalizedJob] = []
    for item in payload["jobs"][:limit]:
        raw_url = str(item.get("link") or "").strip()
        if not raw_url:
            continue
        title = _strip_html(str(item.get("title") or "Untitled"))
        company = str(item.get("company") or "Unknown").strip()
        location = str(item.get("location") or "").strip()
        desc = _strip_html(unescape(str(item.get("snippet") or "")))
        results.append(
            _build_job(
                external_id=str(item.get("id") or raw_url),
                url=raw_url,
                title=title,
                company=company,
                location=location,
                description=desc,
                work_model=_infer_work_model(None, location, f"{title} {desc}"),
                posted_at=str(item.get("updated") or "") or None,
                country=_infer_country(location) or default_country or "",
            )
        )
    return results


async def fetch_jooble_jobs(
    config: dict[str, Any],
    *,
    limit: int = 50,
    rate_limit_seconds: float = 2.0,
    client: httpx.AsyncClient | None = None,
    limiter: DomainRateLimiter | None = None,
) -> list[NormalizedJob]:
    """POST a search query to the Jooble API politely."""
    from yascareer import adapters

    url = resolve_url("jooble", config, limit=limit)
    check_url_literal(url)
    host = urlparse(url).netloc.lower()
    owns_client = client is None
    http = client or httpx.AsyncClient(timeout=15.0, headers={"User-Agent": _USER_AGENT})
    active_limiter = limiter or (adapters.DEFAULT_LIMITER if owns_client else None)
    body = {
        "keywords": str(config.get("keywords") or "").strip()[:100],
        "location": str(config.get("location") or "").strip()[:100],
        "resultonpage": str(max(1, min(limit, 50))),
    }
    try:
        if active_limiter is not None:
            await active_limiter.wait(host, rate_limit_seconds)
        resp = await http.post(url, json=body, headers={"Accept": "application/json"})
        if resp.status_code == 429:
            raise RateLimitedError(host)
        resp.raise_for_status()
        try:
            data = resp.json()
        except ValueError as exc:
            raise FeedFormatError(f"{host} did not return valid JSON") from exc
        return parse_jooble_payload(data, config, limit=limit)
    finally:
        if owns_client:
            await http.aclose()


# ----------------------------------------------------------------------------- XML (feeds)


def _safe_xml_root(content: bytes | str) -> ET.Element:
    """Parse XML while refusing DTDs/entities (billion-laughs and external entity safety)."""
    raw = content.encode("utf-8") if isinstance(content, str) else content
    head = raw[:4096].lower()
    if b"<!doctype" in head or b"<!entity" in raw.lower():
        raise FeedFormatError("XML with a DOCTYPE or entity declaration is refused")
    try:
        return ET.fromstring(raw)
    except ET.ParseError as exc:
        raise FeedFormatError(f"Response is not valid XML: {exc}") from exc


def _local(tag: Any) -> str:
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def _child_text(node: ET.Element, *names: str) -> str:
    wanted = {n.lower() for n in names}
    for child in node:
        if _local(child.tag) in wanted and (child.text or "").strip():
            return (child.text or "").strip()
    return ""


# ----------------------------------------------------------------------------- Personio


def parse_personio_xml(
    content: bytes | str, config: dict[str, Any], limit: int = 50
) -> list[NormalizedJob]:
    """Normalize the public Personio XML feed (<workzag-jobs><position>...)."""
    root = _safe_xml_root(content)
    if _local(root.tag) != "workzag-jobs":
        raise FeedFormatError("Personio response is not a workzag-jobs XML feed")
    slug = str(config.get("company") or "").strip().lower()
    domain = str(config.get("domain") or "de").lower()
    company = _config_company(config, company_from_slug(slug))
    results: list[NormalizedJob] = []
    for pos in root:
        if _local(pos.tag) != "position":
            continue
        if len(results) >= limit:
            break
        job_id = _child_text(pos, "id")
        title = _child_text(pos, "name")
        if not job_id or not title:
            continue
        sections: list[str] = []
        for desc in pos.iter():
            if _local(desc.tag) == "jobdescription":
                name = _child_text(desc, "name")
                value = _strip_html(unescape(_child_text(desc, "value")))
                if value:
                    sections.append(f"{name}: {value}" if name else value)
        description = "\n".join(sections)
        location = _child_text(pos, "office")
        seniority = (
            "junior" if _child_text(pos, "seniority") in ("entry-level", "student") else "unknown"
        )
        keywords = [k.strip().lower() for k in _child_text(pos, "keywords").split(",") if k.strip()]
        results.append(
            _build_job(
                external_id=job_id,
                url=f"https://{slug}.jobs.personio.{domain}/job/{quote(job_id)}",
                title=title,
                company=company,
                location=location,
                description=description,
                work_model=_infer_work_model(None, location, f"{title} {description}"),
                posted_at=_child_text(pos, "createdat") or None,
                seniority=seniority,
                requirements=keywords,
            )
        )
    return results


# ----------------------------------------------------------------------------- RSS / Atom


def _atom_link(entry: ET.Element) -> str:
    fallback = ""
    for child in entry:
        if _local(child.tag) != "link":
            continue
        href = child.attrib.get("href", "").strip()
        if child.attrib.get("rel", "alternate") == "alternate" and href:
            return href
        fallback = fallback or href
    return fallback


def parse_feed(
    content: bytes | str, config: dict[str, Any], *, feed_url: str, limit: int = 50
) -> list[NormalizedJob]:
    """Normalize a generic RSS 2.0 or Atom job feed."""
    root = _safe_xml_root(content)
    kind = _local(root.tag)
    if kind == "rss":
        entries = [e for e in root.iter() if _local(e.tag) == "item"]
    elif kind == "feed":
        entries = [e for e in root if _local(e.tag) == "entry"]
    else:
        raise FeedFormatError("Response is not an RSS or Atom feed")

    host = urlparse(feed_url).netloc.lower()
    colon_format = config.get("title_format") == "company_colon_title" or host.endswith(
        "weworkremotely.com"
    )
    remote_only = bool(config.get("remote_only"))
    fixed_company = str(config.get("company_name") or "").strip()
    default_country = str(config.get("country") or "").strip().upper()
    results: list[NormalizedJob] = []
    for entry in entries:
        if len(results) >= limit:
            break
        link = _atom_link(entry) if kind == "feed" else _child_text(entry, "link")
        raw_title = unescape(_child_text(entry, "title"))
        if not link or not raw_title:
            continue
        company = fixed_company or _child_text(
            entry, "company", "company_name", "creator", "author"
        )
        title = raw_title
        if colon_format and not fixed_company and ": " in raw_title:
            company, title = (part.strip() for part in raw_title.split(": ", 1))
        company = company or "Unknown"
        location = _child_text(entry, "region", "location", "job_location") or (
            "Remote" if remote_only else ""
        )
        description = _strip_html(
            unescape(_child_text(entry, "encoded", "description", "content", "summary"))
        )
        tags = [
            (c.text or "").strip().lower()
            for c in entry
            if _local(c.tag) in ("category", "type", "skills") and (c.text or "").strip()
        ]
        results.append(
            _build_job(
                external_id=_child_text(entry, "guid", "id") or link,
                url=link,
                title=title,
                company=company,
                location=location,
                description=description,
                work_model=_infer_work_model(True if remote_only else None, location, description),
                posted_at=_iso_from_http_date(
                    _child_text(entry, "pubdate", "published", "updated")
                ),
                country=_infer_country(location)
                or default_country
                or ("GLOBAL" if remote_only else ""),
                requirements=tags,
            )
        )
    return results


# ----------------------------------------------------------------------------- JSON-LD

_LD_SCRIPT = re.compile(
    r"<script[^>]+type\s*=\s*[\"']application/ld\+json[\"'][^>]*>(.*?)</script>",
    re.IGNORECASE | re.DOTALL,
)


def _walk_ld(node: Any):
    if isinstance(node, list):
        for item in node:
            yield from _walk_ld(item)
    elif isinstance(node, dict):
        yield node
        for key in ("@graph", "itemListElement", "item", "mainEntity"):
            if key in node:
                yield from _walk_ld(node[key])


def extract_jobposting_jsonld(html: str) -> list[dict[str, Any]]:
    """All schema.org JobPosting objects found in application/ld+json blocks."""
    found: list[dict[str, Any]] = []
    for block in _LD_SCRIPT.findall(html):
        try:
            data = json.loads(unescape(block.strip()))
        except ValueError:
            continue
        for node in _walk_ld(data):
            node_type = node.get("@type")
            types = node_type if isinstance(node_type, list) else [node_type]
            if "JobPosting" in types:
                found.append(node)
    return found


def _ld_text(value: Any) -> str:
    if isinstance(value, dict):
        value = value.get("name") or value.get("@value") or ""
    return str(value or "").strip()


def _ld_location(node: dict[str, Any]) -> str:
    raw = node.get("jobLocation")
    places = raw if isinstance(raw, list) else [raw]
    names: list[str] = []
    for place in places:
        if not isinstance(place, dict):
            continue
        addr = place.get("address") or {}
        if isinstance(addr, dict):
            bits = [
                _ld_text(addr.get("addressLocality")),
                _ld_text(addr.get("addressRegion")),
                _ld_text(addr.get("addressCountry")),
            ]
            name = ", ".join(b for b in bits if b)
        else:
            name = str(addr)
        if name:
            names.append(name)
    return " / ".join(names)


def _ld_expired(node: dict[str, Any]) -> bool:
    raw = str(node.get("validThrough") or "").strip()
    if not raw:
        return False
    try:
        until = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return False
    if until.tzinfo is None:
        until = until.replace(tzinfo=timezone.utc)
    return until < datetime.now(timezone.utc)


def parse_jsonld_jobs(
    html: str, page_url: str, config: dict[str, Any] | None = None, limit: int = 50
) -> list[NormalizedJob]:
    """Normalize JobPosting JSON-LD from a company careers page. Expired postings are skipped."""
    config = config or {}
    results: list[NormalizedJob] = []
    seen: set[str] = set()
    for node in extract_jobposting_jsonld(html):
        if len(results) >= limit:
            break
        if _ld_expired(node):
            continue
        title = _ld_text(node.get("title"))
        if not title:
            continue
        url = _ld_text(node.get("url")) or _ld_text(node.get("sameAs")) or page_url
        try:
            canonical = canonicalize_url(url if url.startswith("http") else page_url)
        except ValueError:
            continue
        if canonical in seen:
            continue
        seen.add(canonical)
        company = _config_company(
            config, _ld_text(node.get("hiringOrganization")) or urlparse(page_url).netloc
        )
        location = _ld_location(node)
        description = _strip_html(unescape(str(node.get("description") or "")))
        telecommute = str(node.get("jobLocationType") or "").upper() == "TELECOMMUTE"
        salary_node = (
            (node.get("baseSalary") or {}).get("value")
            if isinstance(node.get("baseSalary"), dict)
            else None
        )
        sal_min = sal_max = None
        currency = None
        if isinstance(salary_node, dict):
            currency = (node.get("baseSalary") or {}).get("currency")
            for key, name in (("minValue", "min"), ("maxValue", "max")):
                try:
                    num = int(float(salary_node.get(key)))
                except (TypeError, ValueError):
                    continue
                if name == "min":
                    sal_min = num
                else:
                    sal_max = num
        identifier = node.get("identifier")
        ext_id = _ld_text(identifier.get("value") if isinstance(identifier, dict) else identifier)
        results.append(
            _build_job(
                external_id=ext_id or canonical,
                url=canonical,
                title=title,
                company=company,
                location=location or ("Remote" if telecommute else ""),
                description=description,
                work_model=_infer_work_model(True if telecommute else None, location, description),
                posted_at=_ld_text(node.get("datePosted")) or None,
                salary=(sal_min, sal_max, currency),
            )
        )
    return results


async def fetch_jsonld_page(
    url: str,
    *,
    client: httpx.AsyncClient | None = None,
    page_adapter: Any | None = None,
    browser_engine: str = "auto",
    rate_limit_seconds: float = 2.0,
    limiter: DomainRateLimiter | None = None,
    sleep: Callable[[float], Awaitable[Any]] | None = None,
) -> str:
    """Fetch a careers page through the BrowserAdapter after a robots.txt check."""
    from yascareer import adapters
    from yascareer.browser_adapter import BrowserAdapterError, resolve_browser_adapter

    host = urlparse(url).netloc.lower()
    owns_client = client is None
    robots_client = client or httpx.AsyncClient(timeout=8.0, headers={"User-Agent": _USER_AGENT})
    try:
        if not await robots_allowed(robots_client, url, check_dns=owns_client):
            raise BlockedSourceError(f"robots.txt on {host} does not allow fetching this page.")
    finally:
        if owns_client:
            await robots_client.aclose()

    active_limiter = limiter or (adapters.DEFAULT_LIMITER if owns_client else None)
    if active_limiter is not None:
        await active_limiter.wait(host, rate_limit_seconds)
    adapter = page_adapter or resolve_browser_adapter(browser_engine)
    try:
        result = await adapter.fetch_page(url, timeout_s=15.0)
    except BrowserAdapterError as exc:
        raise RuntimeError(str(exc)) from exc
    return result.content


async def fetch_jsonld_jobs(
    config: dict[str, Any],
    *,
    limit: int = 50,
    rate_limit_seconds: float = 2.0,
    client: httpx.AsyncClient | None = None,
    page_adapter: Any | None = None,
    limiter: DomainRateLimiter | None = None,
    sleep: Callable[[float], Awaitable[Any]] | None = None,
) -> list[NormalizedJob]:
    url = resolve_url("jsonld", config)
    html = await fetch_jsonld_page(
        url,
        client=client,
        page_adapter=page_adapter,
        browser_engine=str(config.get("browser_engine") or "auto"),
        rate_limit_seconds=rate_limit_seconds,
        limiter=limiter,
        sleep=sleep,
    )
    return parse_jsonld_jobs(html, url, config, limit=limit)
