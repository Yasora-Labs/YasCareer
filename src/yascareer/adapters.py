"""Authorized public job feed adapters with rate limiting, retries, and canonical URLs."""

from __future__ import annotations

import asyncio
import hashlib
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import httpx

from yascareer.db import redact_sensitive, utc_now
from yascareer.netguard import UnsafeTargetError, check_url_literal, guarded_get

ALLOWED_ADAPTER_TYPES = frozenset({"arbeitnow", "remotive", "greenhouse", "manual"})
BLOCKED_DOMAINS = frozenset(
    {
        "linkedin.com",
        "www.linkedin.com",
        "indeed.com",
        "www.indeed.com",
        "glassdoor.com",
        "www.glassdoor.com",
    }
)

_TRACKING_PARAMS = frozenset(
    {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "ref", "gh_src"}
)


class BlockedSourceError(ValueError):
    """Raised when a source violates authorized-source or anti-bypass policy."""


@dataclass(frozen=True)
class NormalizedJob:
    external_id: str
    canonical_url: str
    dedupe_key: str
    title: str
    company: str
    location: str
    country: str
    work_model: str
    travel_required: int | None
    languages: list[str]
    seniority: str
    salary_min: int | None
    salary_max: int | None
    salary_currency: str | None
    description: str
    requirements: list[str]
    posted_at: str | None


def canonicalize_url(raw_url: str) -> str:
    """Normalize URL by stripping tracking query params and trailing slash."""
    parsed = urlparse(raw_url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Invalid job URL: {raw_url!r}")
    host = parsed.netloc.lower()
    if host in BLOCKED_DOMAINS or any(host.endswith(f".{d}") for d in BLOCKED_DOMAINS):
        raise BlockedSourceError(f"Domain {host} is blocked (requires authorized API/export).")
    kept_params = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if k not in _TRACKING_PARAMS
    ]
    clean_path = parsed.path.rstrip("/") or "/"
    return urlunparse((parsed.scheme.lower(), host, clean_path, "", urlencode(kept_params), ""))


def compute_dedupe_key(company: str, title: str, location: str) -> str:
    """Compute stable normalized hash for cross-source deduplication."""
    norm = "|".join(
        re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", part.lower())).strip()
        for part in (company, title, location)
    )
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:24]


def _strip_html(raw: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw)
    return re.sub(r"\s+", " ", text).strip()


def _infer_work_model(remote_flag: bool | None, location: str, text: str) -> str:
    combined = f"{location} {text}".lower()
    if remote_flag is True or re.search(r"\b(100%\s*remote|fully remote|remote only)\b", combined):
        return "remote"
    if re.search(r"\bhybrid\b", combined):
        return "hybrid"
    if re.search(r"\b(on-?site|in-?office)\b", combined):
        return "onsite"
    if re.search(r"\bremote\b", combined):
        return "remote"
    return "unknown"


def _infer_travel(text: str) -> int | None:
    lower = text.lower()
    if re.search(r"\b(no travel|0%\s*travel|without travel)\b", lower):
        return 0
    travel_re = r"\b(travel required|willingness to travel|business travel|up to \d+%\s*travel)\b"
    if re.search(travel_re, lower):
        return 1
    return None


def _infer_languages(text: str) -> list[str]:
    lower = text.lower()
    langs: list[str] = []
    if re.search(r"\b(english|englisch)\b", lower):
        langs.append("en")
    if re.search(r"\b(german|deutsch)\b", lower):
        langs.append("de")
    if not langs and lower:
        langs.append("en")
    return langs


def _infer_country(location: str) -> str:
    lower = location.lower()
    de_cities = (
        "germany",
        "deutschland",
        "berlin",
        "munich",
        "münchen",
        "hamburg",
        "frankfurt",
        "cologne",
        "köln",
        "stuttgart",
    )
    if any(tok in lower for tok in de_cities):
        return "DE"
    if "worldwide" in lower or "anywhere" in lower or "global" in lower:
        return "GLOBAL"
    if "europe" in lower or "eu" == lower.strip():
        return "EU"
    if "united states" in lower or "usa" in lower:
        return "US"
    if "united kingdom" in lower or "uk" in lower or "london" in lower:
        return "UK"
    return ""


async def fetch_json_with_retry(
    url: str,
    *,
    rate_limit_seconds: float = 2.0,
    max_attempts: int = 3,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Fetch JSON from an authorized public endpoint with polite rate limit and retries."""
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    if host in BLOCKED_DOMAINS:
        raise BlockedSourceError(f"Blocked source domain: {host}")

    last_exc: Exception | None = None
    owns_client = client is None
    if client is None:
        client = httpx.AsyncClient(
            timeout=15.0,
            headers={
                "User-Agent": "YasCareer/0.1 (local-first job assistant; +https://github.com/Yasora-Labs/YasCareer)"
            },
        )
    try:
        for attempt in range(1, max_attempts + 1):
            try:
                resp = await guarded_get(client, url, check_dns=owns_client)
                if resp.status_code in (403, 429):
                    if attempt == max_attempts:
                        resp.raise_for_status()
                    await asyncio.sleep(min(rate_limit_seconds * attempt, 5.0))
                    continue
                resp.raise_for_status()
                return resp.json()
            except UnsafeTargetError as exc:
                raise BlockedSourceError(str(exc)) from exc
            except (httpx.HTTPError, ValueError) as exc:
                last_exc = exc
                if attempt < max_attempts:
                    await asyncio.sleep(min(0.5 * attempt, rate_limit_seconds))
        raise last_exc or RuntimeError("fetch failed without an error")
    finally:
        if owns_client:
            await client.aclose()


def parse_arbeitnow_payload(payload: dict[str, Any], limit: int = 50) -> list[NormalizedJob]:
    """Normalize Arbeitnow public JSON API response."""
    items = payload.get("data", [])
    results: list[NormalizedJob] = []
    for item in items[:limit]:
        raw_url = item.get("url") or ""
        if not raw_url:
            continue
        canonical = canonicalize_url(raw_url)
        title = str(item.get("title") or "Untitled").strip()
        company = str(item.get("company_name") or "Unknown").strip()
        location = str(item.get("location") or "").strip()
        desc = _strip_html(str(item.get("description") or ""))
        tags = [str(t).strip().lower() for t in (item.get("tags") or []) if str(t).strip()]
        work_model = _infer_work_model(bool(item.get("remote")), location, desc)
        country = _infer_country(location) or "DE"
        created_at = item.get("created_at")
        posted_at = str(created_at) if created_at is not None else utc_now()
        results.append(
            NormalizedJob(
                external_id=str(item.get("slug") or canonical),
                canonical_url=canonical,
                dedupe_key=compute_dedupe_key(company, title, location),
                title=title,
                company=company,
                location=location,
                country=country,
                work_model=work_model,
                travel_required=_infer_travel(desc),
                languages=_infer_languages(f"{title} {desc}"),
                seniority="unknown",
                salary_min=None,
                salary_max=None,
                salary_currency=None,
                description=desc[:8000],
                requirements=tags,
                posted_at=posted_at,
            )
        )
    return results


def parse_remotive_payload(payload: dict[str, Any], limit: int = 50) -> list[NormalizedJob]:
    """Normalize Remotive public JSON API response."""
    items = payload.get("jobs", [])
    results: list[NormalizedJob] = []
    for item in items[:limit]:
        raw_url = item.get("url") or ""
        if not raw_url:
            continue
        canonical = canonicalize_url(raw_url)
        title = str(item.get("title") or "Untitled").strip()
        company = str(item.get("company_name") or "Unknown").strip()
        location = str(item.get("candidate_required_location") or "Remote").strip()
        desc = _strip_html(str(item.get("description") or ""))
        tags = [str(t).strip().lower() for t in (item.get("tags") or []) if str(t).strip()]
        results.append(
            NormalizedJob(
                external_id=str(item.get("id") or canonical),
                canonical_url=canonical,
                dedupe_key=compute_dedupe_key(company, title, location),
                title=title,
                company=company,
                location=location,
                country=_infer_country(location) or "GLOBAL",
                work_model="remote",
                travel_required=_infer_travel(desc),
                languages=_infer_languages(f"{title} {desc}"),
                seniority="unknown",
                salary_min=None,
                salary_max=None,
                salary_currency=None,
                description=desc[:8000],
                requirements=tags,
                posted_at=str(item.get("publication_date") or utc_now()),
            )
        )
    return results


def parse_greenhouse_payload(
    payload: dict[str, Any], board_token: str, limit: int = 50
) -> list[NormalizedJob]:
    """Normalize Greenhouse public board JSON API response."""
    items = payload.get("jobs", [])
    results: list[NormalizedJob] = []
    for item in items[:limit]:
        raw_url = item.get("absolute_url") or ""
        if not raw_url:
            continue
        canonical = canonicalize_url(raw_url)
        title = str(item.get("title") or "Untitled").strip()
        loc_obj = item.get("location") or {}
        location = str(loc_obj.get("name") or "").strip() if isinstance(loc_obj, dict) else ""
        desc = _strip_html(str(item.get("content") or ""))
        results.append(
            NormalizedJob(
                external_id=str(item.get("id") or canonical),
                canonical_url=canonical,
                dedupe_key=compute_dedupe_key(board_token, title, location),
                title=title,
                company=board_token,
                location=location,
                country=_infer_country(location),
                work_model=_infer_work_model(None, location, desc),
                travel_required=_infer_travel(desc),
                languages=_infer_languages(f"{title} {desc}"),
                seniority="unknown",
                salary_min=None,
                salary_max=None,
                salary_currency=None,
                description=desc[:8000],
                requirements=[],
                posted_at=str(item.get("updated_at") or utc_now()),
            )
        )
    return results


def _public_source_url(raw: str) -> str:
    url = canonicalize_url(raw)
    try:
        check_url_literal(url)
    except UnsafeTargetError as exc:
        raise BlockedSourceError(str(exc)) from exc
    return url


def resolve_source_url(adapter_type: str, config: dict[str, Any]) -> str | None:
    """Resolve and validate the target URL for an authorized adapter."""
    if adapter_type not in ALLOWED_ADAPTER_TYPES:
        raise BlockedSourceError(f"Unsupported or unauthorized adapter: {adapter_type}")
    if adapter_type == "manual":
        return None
    if adapter_type == "arbeitnow":
        raw = str(config.get("url") or "https://www.arbeitnow.com/api/job-board-api")
        return _public_source_url(raw)
    if adapter_type == "remotive":
        raw = str(config.get("url") or "https://remotive.com/api/remote-jobs")
        return _public_source_url(raw)
    if adapter_type == "greenhouse":
        token = str(config.get("board_token") or "").strip()
        if not token or not re.match(r"^[a-zA-Z0-9_-]+$", token):
            raise ValueError("Greenhouse adapter requires a valid board_token")
        return f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"
    return None


async def validate_source_connection(
    adapter_type: str,
    config: dict[str, Any],
    *,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Validate source policy and connectivity without throwing unhandled errors."""
    try:
        url = resolve_source_url(adapter_type, config)
    except BlockedSourceError as exc:
        return {"ok": False, "status": "blocked", "message": redact_sensitive(str(exc))}
    except ValueError as exc:
        return {"ok": False, "status": "invalid", "message": redact_sensitive(str(exc))}

    if url is None:
        return {"ok": True, "status": "manual", "message": "Manual local source ready."}

    owns_client = client is None
    if client is None:
        client = httpx.AsyncClient(
            timeout=8.0,
            headers={
                "User-Agent": (
                    "YasCareer/0.1 (local-first job assistant; "
                    "+https://github.com/Yasora-Labs/YasCareer)"
                )
            },
        )
    try:
        resp = await guarded_get(client, url, check_dns=owns_client)
        if resp.status_code >= 400:
            return {
                "ok": False,
                "status": "error",
                "message": f"Source returned HTTP {resp.status_code}.",
            }
        return {"ok": True, "status": "ok", "message": f"Connected (HTTP {resp.status_code})."}
    except UnsafeTargetError as exc:
        return {"ok": False, "status": "blocked", "message": redact_sensitive(str(exc))}
    except httpx.HTTPError as exc:
        return {
            "ok": False,
            "status": "offline",
            "message": f"Connection unavailable: {redact_sensitive(str(exc))}",
        }
    finally:
        if owns_client:
            await client.aclose()


async def fetch_source_jobs(
    adapter_type: str,
    config: dict[str, Any],
    *,
    rate_limit_seconds: float = 2.0,
    limit: int = 50,
    client: httpx.AsyncClient | None = None,
) -> list[NormalizedJob]:
    """Fetch and normalize jobs for an authorized adapter type."""
    if adapter_type not in ALLOWED_ADAPTER_TYPES:
        raise BlockedSourceError(f"Unsupported or unauthorized adapter: {adapter_type}")

    if adapter_type == "arbeitnow":
        url = _public_source_url(
            str(config.get("url") or "https://www.arbeitnow.com/api/job-board-api")
        )
        payload = await fetch_json_with_retry(
            url, rate_limit_seconds=rate_limit_seconds, client=client
        )
        return parse_arbeitnow_payload(payload, limit=limit)

    if adapter_type == "remotive":
        url = _public_source_url(str(config.get("url") or "https://remotive.com/api/remote-jobs"))
        payload = await fetch_json_with_retry(
            url, rate_limit_seconds=rate_limit_seconds, client=client
        )
        return parse_remotive_payload(payload, limit=limit)

    if adapter_type == "greenhouse":
        token = str(config.get("board_token") or "").strip()
        if not token or not re.match(r"^[a-zA-Z0-9_-]+$", token):
            raise ValueError("Greenhouse adapter requires a valid board_token")
        url = f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"
        payload = await fetch_json_with_retry(
            url, rate_limit_seconds=rate_limit_seconds, client=client
        )
        return parse_greenhouse_payload(payload, board_token=token, limit=limit)

    return []
