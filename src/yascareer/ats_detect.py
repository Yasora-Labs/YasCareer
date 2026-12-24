"""Detect a company's public ATS feed from a careers URL ("Track any company").

Order: (1) the URL itself is a Personio / Greenhouse / Lever / Ashby / SmartRecruiters /
Workable board, (2) the careers page embeds or links to one, (3) the page carries schema.org
JobPosting JSON-LD. Steps 2-3 fetch the page through the BrowserAdapter and only after
robots.txt allows it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx

from yascareer.adapters import (
    _USER_AGENT,
    BlockedSourceError,
    canonicalize_url,
    validate_source_connection,
)
from yascareer.netguard import UnsafeTargetError, check_url_literal, robots_allowed
from yascareer.regional_adapters import (
    company_from_slug,
    extract_jobposting_jsonld,
)

_PERSONIO_HOST = re.compile(r"^([a-z0-9][a-z0-9-]*)\.jobs\.personio\.(de|com)$")
_GREENHOUSE_HOSTS = frozenset(
    {
        "boards.greenhouse.io",
        "job-boards.greenhouse.io",
        "boards.eu.greenhouse.io",
        "job-boards.eu.greenhouse.io",
        "boards-api.greenhouse.io",
    }
)
_LEVER_HOSTS = frozenset({"jobs.lever.co", "jobs.eu.lever.co", "api.lever.co", "api.eu.lever.co"})
_ASHBY_HOSTS = frozenset({"jobs.ashbyhq.com", "api.ashbyhq.com"})
_SMARTRECRUITERS_HOSTS = frozenset({"jobs.smartrecruiters.com", "api.smartrecruiters.com"})
_WORKABLE_HOSTS = frozenset({"apply.workable.com"})
_SLUG = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]*$")
_URL_IN_HTML = re.compile(r"""https?://[^\s"'<>\\)]+""", re.IGNORECASE)
_ATS_LABEL = {
    "personio": "Personio",
    "greenhouse": "Greenhouse",
    "lever": "Lever",
    "ashby": "Ashby",
    "smartrecruiters": "SmartRecruiters",
    "workable": "Workable",
    "jsonld": "Careers page",
}


class DetectionError(RuntimeError):
    """The careers page could not be loaded for detection."""


@dataclass
class DetectedSource:
    adapter_type: str
    company: str
    config: dict[str, Any]
    via: str = "url"
    rate_limit_seconds: float = 2.0
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return f"{self.company} ({_ATS_LABEL[self.adapter_type]})"


def detect_from_url(raw_url: str) -> DetectedSource | None:
    """Recognise a supported public ATS board URL without any network access."""
    parsed = urlparse(raw_url.strip())
    host = (parsed.hostname or "").lower()
    segments = [s for s in parsed.path.split("/") if s]

    match = _PERSONIO_HOST.match(host)
    if match:
        slug, domain = match.group(1), match.group(2)
        return DetectedSource(
            "personio", company_from_slug(slug), {"company": slug, "domain": domain}
        )

    if host in _GREENHOUSE_HOSTS:
        slug = ""
        if segments[:1] == ["embed"]:
            slug = (parse_qs(parsed.query).get("for") or [""])[0]
        elif segments[:2] == ["v1", "boards"] and len(segments) > 2:
            slug = segments[2]
        elif segments:
            slug = segments[0]
        if slug and _SLUG.match(slug):
            return DetectedSource("greenhouse", company_from_slug(slug), {"board_token": slug})

    if host in _LEVER_HOSTS:
        eu = ".eu." in host
        if host.startswith("api.") and segments[:2] == ["v0", "postings"]:
            segments = segments[2:]
        slug = segments[0] if segments else ""
        if slug and _SLUG.match(slug):
            config: dict[str, Any] = {"company": slug}
            if eu:
                config["region"] = "eu"
            return DetectedSource("lever", company_from_slug(slug), config)

    if host in _ASHBY_HOSTS:
        if host == "api.ashbyhq.com" and segments[:2] == ["posting-api", "job-board"]:
            segments = segments[2:]
        slug = segments[0] if segments else ""
        if slug and _SLUG.match(slug):
            return DetectedSource("ashby", company_from_slug(slug), {"company": slug})

    if host in _SMARTRECRUITERS_HOSTS:
        if host == "api.smartrecruiters.com" and segments[:2] == ["v1", "companies"]:
            segments = segments[2:]
        slug = segments[0] if segments else ""
        if slug and _SLUG.match(slug):
            return DetectedSource("smartrecruiters", company_from_slug(slug), {"company": slug})

    if host in _WORKABLE_HOSTS:
        if segments[:4] == ["api", "v1", "widget", "accounts"]:
            segments = segments[4:]
        slug = segments[0] if segments else ""
        if slug and slug not in ("api", "j") and _SLUG.match(slug):
            return DetectedSource("workable", company_from_slug(slug), {"company": slug})
    return None


def detect_from_html(html: str, page_url: str) -> DetectedSource | None:
    """Find an embedded ATS link, else JobPosting JSON-LD, in a careers page."""
    for found in _URL_IN_HTML.findall(html):
        hit = detect_from_url(found.rstrip(".,;"))
        if hit is not None:
            hit.via = "page_link"
            return hit
    postings = extract_jobposting_jsonld(html)
    if postings:
        org = postings[0].get("hiringOrganization")
        company = (org.get("name") if isinstance(org, dict) else org) or urlparse(page_url).netloc
        return DetectedSource(
            "jsonld",
            str(company).strip(),
            {"url": canonicalize_url(page_url)},
            via="jsonld",
            extra={"postings": len(postings)},
        )
    return None


async def detect_ats_source(
    url: str,
    *,
    client: httpx.AsyncClient | None = None,
    page_adapter: Any | None = None,
) -> dict[str, Any]:
    """Resolve ``url`` to a supported public feed and validate it.

    Raises BlockedSourceError (blocked domain, unsafe target or robots.txt) and ValueError
    (not an http(s) URL). Returns {"detected": False, ...} when nothing supported is found.
    """
    raw = (url or "").strip()
    if not raw or not raw.lower().startswith(("http://", "https://")):
        raise ValueError("Enter a company careers URL starting with http:// or https://")
    clean = canonicalize_url(raw)  # raises BlockedSourceError for restricted boards
    try:
        check_url_literal(clean)
    except UnsafeTargetError as exc:
        raise BlockedSourceError(str(exc)) from exc

    owns_client = client is None
    http = client or httpx.AsyncClient(timeout=8.0, headers={"User-Agent": _USER_AGENT})
    try:
        hit = detect_from_url(raw)
        page_html: str | None = None
        if hit is None:
            page_html = await _load_page(clean, http, owns_client, page_adapter)
            hit = detect_from_html(page_html, clean)
        if hit is None:
            return {
                "detected": False,
                "message": (
                    "No supported public feed found (Personio, Greenhouse, Lever, Ashby, "
                    "SmartRecruiters, Workable, or JobPosting JSON-LD). Add the company manually "
                    "or import a job alert."
                ),
            }
        if hit.adapter_type == "jsonld":
            validation = {
                "ok": True,
                "status": "ok",
                "message": f"Found {hit.extra.get('postings', 0)} JobPosting entries on the page.",
            }
        else:
            validation = await validate_source_connection(hit.adapter_type, hit.config, client=http)
        return {
            "detected": True,
            "adapter_type": hit.adapter_type,
            "name": hit.name,
            "company": hit.company,
            "config": hit.config,
            "rate_limit_seconds": hit.rate_limit_seconds,
            "via": hit.via,
            "validation": validation,
            "message": f"Detected {_ATS_LABEL[hit.adapter_type]} for {hit.company}.",
        }
    finally:
        if owns_client:
            await http.aclose()


async def _load_page(
    url: str, http: httpx.AsyncClient, owns_client: bool, page_adapter: Any | None
) -> str:
    from yascareer.browser_adapter import BrowserAdapterError, resolve_browser_adapter

    host = urlparse(url).netloc
    if not await robots_allowed(http, url, check_dns=owns_client):
        raise BlockedSourceError(f"robots.txt on {host} does not allow fetching this page.")
    adapter = page_adapter or resolve_browser_adapter("auto")
    try:
        result = await adapter.fetch_page(url, timeout_s=15.0)
    except BrowserAdapterError as exc:
        raise DetectionError(f"Could not load {host}: {exc}") from exc
    return result.content
