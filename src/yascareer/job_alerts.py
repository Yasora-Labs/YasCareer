"""Dedicated email Job Alert & link-import parsers for LinkedIn, XING, StepStone, and Indeed.

Zero scraping or automated requests to restricted boards: users paste a job alert email or
share job links they already received, and this module extracts normalized job entries so they
enter YasCareer's standard deduplication and CV-screening pipeline.
"""

from __future__ import annotations

import hashlib
import re
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from yascareer.adapters import (
    NormalizedJob,
    _infer_country,
    _infer_languages,
    _infer_travel,
    _infer_work_model,
    compute_dedupe_key,
)
from yascareer.db import utc_now

_URL_RE = re.compile(r"https?://[^\s<>\"')]+", re.IGNORECASE)

_KEEP_QUERY_PARAMS: dict[str, frozenset[str]] = {
    "indeed": frozenset({"jk", "vjk"}),
    "linkedin": frozenset(),
    "xing": frozenset(),
    "stepstone": frozenset(),
    "generic": frozenset(),
}

_STRIP_PARAMS = frozenset(
    {
        "utm_source",
        "utm_medium",
        "utm_campaign",
        "utm_term",
        "utm_content",
        "trk",
        "trkemail",
        "refid",
        "trackingid",
        "midtoken",
        "midsig",
        "lipi",
        "eBP",
        "from",
        "vjs",
        "advn",
        "adid",
        "cid",
    }
)


def detect_alert_provider(subject: str = "", sender: str = "", body: str = "") -> str:
    """Identify which job board produced the alert (linkedin, xing, stepstone, indeed, generic)."""
    combined = f"{sender} {subject} {body}".lower()
    if (
        "linkedin.com" in combined
        or "jobalerts-noreply@linkedin" in combined
        or "linkedin" in sender.lower()
    ):
        return "linkedin"
    if "xing.com" in combined or "xing" in sender.lower():
        return "xing"
    if "stepstone." in combined or "stepstone" in sender.lower():
        return "stepstone"
    if "indeed." in combined or "indeed" in sender.lower():
        return "indeed"
    return "generic"


def canonicalize_alert_url(raw_url: str, provider: str = "generic") -> str:
    """Normalize a user-imported job alert URL without blocking restricted board domains.

    This URL is stored strictly as a user reference link; YasCareer never fetches it.
    """
    cleaned = raw_url.strip().rstrip(".,;)]>")
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Invalid job alert URL: {raw_url!r}")
    host = parsed.netloc.lower()
    path = parsed.path.rstrip("/") or "/"

    # Normalize LinkedIn job view URLs to /jobs/view/<id>
    if "linkedin.com" in host:
        match = re.search(r"/jobs/view/(\d+)", path)
        if match:
            path = f"/jobs/view/{match.group(1)}"

    keep = _KEEP_QUERY_PARAMS.get(provider, frozenset())
    kept_params = []
    for k, v in parse_qsl(parsed.query, keep_blank_values=False):
        kl = k.lower()
        if keep:
            if kl in keep:
                kept_params.append((k, v))
        elif kl not in _STRIP_PARAMS:
            kept_params.append((k, v))

    return urlunparse((parsed.scheme.lower(), host, path, "", urlencode(kept_params), ""))


def _is_job_url(url: str, provider: str) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    path = parsed.path.lower()
    if any(skip in path for skip in ("unsubscribe", "preferences", "settings", "privacy", "help")):
        return False
    if provider == "linkedin" or "linkedin.com" in host:
        return "/jobs/view/" in path or "/comm/jobs/view/" in path or "/jobs/" in path
    if provider == "xing" or "xing.com" in host:
        return "/jobs/" in path
    if provider == "stepstone" or "stepstone." in host:
        return "stellenangebote" in path or "/job/" in path or "/jobs/" in path or "--" in path
    if provider == "indeed" or "indeed." in host:
        return (
            "/viewjob" in path
            or "/rc/clk" in path
            or "jk=" in parsed.query.lower()
            or "/job/" in path
        )
    return True


def _extract_meta_from_context(
    context_lines: list[str], fallback_title: str
) -> tuple[str, str, str]:
    """Extract (title, company, location) from non-URL lines immediately preceding a job link."""
    cleaned = [
        re.sub(r"^[\-\*•·\d.)\s]+", "", ln).strip()
        for ln in context_lines
        if ln.strip() and not _URL_RE.search(ln)
    ]
    cleaned = [
        ln
        for ln in cleaned
        if not re.match(r"^(view job|apply now|see all jobs|jetzt bewerben|zum job)\b", ln, re.I)
    ]
    if not cleaned:
        return fallback_title, "Unknown", ""

    # Single-line formats:
    # "Senior Python Engineer - Acme GmbH - Berlin, Germany"
    # "Senior Python Engineer | Acme GmbH | Remote"
    # "Senior Python Engineer at Acme GmbH (Berlin)"
    if len(cleaned) == 1:
        line = cleaned[0]
        parts = [p.strip() for p in re.split(r"\s+[\-|·•—]\s+", line) if p.strip()]
        if len(parts) >= 3:
            return parts[0], parts[1], parts[2]
        if len(parts) == 2:
            return parts[0], parts[1], ""
        at_match = re.match(r"^(.+?)\s+(?:at|bei|@)\s+(.+?)(?:\s*\(([^)]+)\))?$", line, re.I)
        if at_match:
            return (
                at_match.group(1).strip(),
                at_match.group(2).strip(),
                (at_match.group(3) or "").strip(),
            )
        return line, "Unknown", ""

    # Multi-line email alert card format (LinkedIn / XING / StepStone / Indeed):
    # Line -3: Title
    # Line -2: Company (or "Company · Location")
    # Line -1: Location (optional)
    tail = cleaned[-3:]
    if len(tail) == 2:
        title = tail[0]
        sub = [p.strip() for p in re.split(r"\s+[·•|\-—]\s+", tail[1]) if p.strip()]
        if len(sub) >= 2:
            return title, sub[0], sub[1]
        return title, tail[1], ""

    title, second, third = tail[0], tail[1], tail[2]
    # If third line looks like "Posted 2 days ago", treat second as "Company · Location"
    if re.search(r"\b(ago|vor \d+|easy apply|schnellbewerbung)\b", third, re.I):
        sub = [p.strip() for p in re.split(r"\s+[·•|\-—]\s+", second) if p.strip()]
        if len(sub) >= 2:
            return title, sub[0], sub[1]
        return title, second, ""
    return title, second, third


def _default_country_for_url(url: str, provider: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    if host.endswith(".de") or provider in ("xing", "stepstone"):
        return "DE"
    if host.endswith(".co.uk"):
        return "UK"
    if host.endswith(".nl"):
        return "NL"
    if host.endswith(".fr"):
        return "FR"
    if host.endswith(".at"):
        return "AT"
    if host.endswith(".ch"):
        return "CH"
    return ""


def parse_job_alert(
    *,
    subject: str = "",
    sender: str = "",
    body: str = "",
    source_hint: str = "",
) -> dict[str, object]:
    """Parse a pasted job alert email or list of links into NormalizedJob objects.

    Returns ``{"provider": str, "jobs": list[NormalizedJob]}``.
    """
    provider = (
        source_hint.strip().lower()
        if source_hint.strip()
        else detect_alert_provider(subject, sender, body)
    )
    if provider not in ("linkedin", "xing", "stepstone", "indeed", "generic"):
        provider = detect_alert_provider(subject, sender, body)

    lines = body.splitlines()
    jobs: list[NormalizedJob] = []
    seen_urls: set[str] = set()
    now = utc_now()

    context: list[str] = []
    for idx, raw_line in enumerate(lines):
        found_urls = _URL_RE.findall(raw_line)
        if not found_urls:
            if raw_line.strip():
                context.append(raw_line.strip())
                context = context[-4:]
            else:
                context = []
            continue

        # Also keep any non-URL text on the same line as context
        inline_text = _URL_RE.sub("", raw_line).strip(" -|·•:")
        if inline_text:
            context.append(inline_text)

        for raw_url in found_urls:
            if not _is_job_url(raw_url, provider):
                continue
            try:
                canonical = canonicalize_alert_url(raw_url, provider)
            except ValueError:
                continue
            if canonical in seen_urls:
                continue
            seen_urls.add(canonical)

            # Peek 1-2 lines ahead for optional snippet text
            snippet_lines = [
                lines[j].strip()
                for j in range(idx + 1, min(len(lines), idx + 3))
                if lines[j].strip() and not _URL_RE.search(lines[j])
            ]
            fallback_title = subject.strip() or f"Imported {provider.title()} job"
            title, company, location = _extract_meta_from_context(context, fallback_title)
            description = " ".join(
                part
                for part in (
                    f"Imported from {provider} job alert.",
                    subject.strip(),
                    " ".join(snippet_lines),
                )
                if part
            ).strip()
            country = _infer_country(location) or _default_country_for_url(canonical, provider)
            url_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]
            ext_id = f"alert-{provider}-{url_hash}"
            jobs.append(
                NormalizedJob(
                    external_id=ext_id,
                    canonical_url=canonical,
                    dedupe_key=compute_dedupe_key(company, title, location),
                    title=title[:200],
                    company=company[:160],
                    location=location[:160],
                    country=country,
                    work_model=_infer_work_model(None, location, f"{title} {description}"),
                    travel_required=_infer_travel(description),
                    languages=_infer_languages(f"{title} {description}"),
                    seniority="unknown",
                    salary_min=None,
                    salary_max=None,
                    salary_currency=None,
                    description=description[:8000],
                    requirements=[],
                    posted_at=now,
                )
            )
        context = []

    return {"provider": provider, "jobs": jobs}
