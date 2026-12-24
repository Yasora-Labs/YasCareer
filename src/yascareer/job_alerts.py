"""Dedicated email Job Alert & link-import parsers for restricted & international job boards.

Zero scraping or automated requests to restricted boards: users paste a job alert email
(plain text or HTML) or share job links they already received, and this module extracts
normalized job entries so they enter YasCareer's standard deduplication and CV-screening
pipeline.
"""

from __future__ import annotations

import hashlib
import re
from html import unescape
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
_HTML_ANCHOR_RE = re.compile(
    r"""<a\b[^>]*href\s*=\s*["'](https?://[^"']+)["'][^>]*>(.*?)</a>""",
    re.IGNORECASE | re.DOTALL,
)
_SALARY_RE = re.compile(
    r"(?:(€|EUR|\$|USD|£|GBP|CHF)\s*)?"
    r"(\d{2,3}(?:[.,]\d{3})|\d{2,3}\s*k)"
    r"(?:\s*[-–—to]+\s*(?:€|EUR|\$|USD|£|GBP|CHF)?\s*(\d{2,3}(?:[.,]\d{3})|\d{2,3}\s*k))?"
    r"(?:\s*(€|EUR|\$|USD|£|GBP|CHF))?",
    re.IGNORECASE,
)

_KEEP_QUERY_PARAMS: dict[str, frozenset[str]] = {
    "indeed": frozenset({"jk", "vjk"}),
    "linkedin": frozenset(),
    "xing": frozenset(),
    "stepstone": frozenset(),
    "glassdoor": frozenset({"jobListingId", "jl"}),
    "monster": frozenset(),
    "wttj": frozenset(),
    "wellfound": frozenset(),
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
        "ebp",
        "from",
        "vjs",
        "advn",
        "adid",
        "cid",
    }
)


def detect_alert_provider(subject: str = "", sender: str = "", body: str = "") -> str:
    """Identify which job board produced the alert."""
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
    if "glassdoor." in combined or "glassdoor" in sender.lower():
        return "glassdoor"
    if "welcometothejungle." in combined:
        return "wttj"
    if "wellfound.com" in combined or "angel.co" in combined:
        return "wellfound"
    if "monster." in combined:
        return "monster"
    return "generic"


def canonicalize_alert_url(raw_url: str, provider: str = "generic") -> str:
    """Normalize a user-imported job alert URL without blocking restricted board domains.

    This URL is stored strictly as a user reference link; YasCareer never fetches it.
    """
    cleaned = unescape(raw_url).strip().rstrip(".,;)]>")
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

    keep = {k.lower() for k in _KEEP_QUERY_PARAMS.get(provider, frozenset())}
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
    skip_words = (
        "unsubscribe",
        "preferences",
        "settings",
        "privacy",
        "help",
        "notification",
        "email-preferences",
    )
    if any(skip in path for skip in skip_words):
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
    if provider == "glassdoor" or "glassdoor." in host:
        return "/job-listing/" in path or "/partner/joblisting" in path or "joblistingid=" in (
            parsed.query.lower()
        )
    if provider == "wttj" or "welcometothejungle." in host:
        return "/jobs/" in path
    if provider == "wellfound" or "wellfound.com" in host:
        return "/jobs/" in path or "/l/" in path
    return True


def _parse_salary_num(token: str) -> int | None:
    cleaned = token.strip().lower().replace(" ", "")
    if cleaned.endswith("k"):
        try:
            return int(float(cleaned[:-1]) * 1000)
        except ValueError:
            return None
    digits = re.sub(r"[.,]", "", cleaned)
    if digits.isdigit():
        val = int(digits)
        if 15_000 <= val <= 1_000_000:
            return val
    return None


def _extract_salary(text: str) -> tuple[int | None, int | None, str | None]:
    currency_map = {
        "€": "EUR",
        "eur": "EUR",
        "$": "USD",
        "usd": "USD",
        "£": "GBP",
        "gbp": "GBP",
        "chf": "CHF",
    }
    m = _SALARY_RE.search(text)
    if not m:
        return None, None, None
    cur_raw = (m.group(1) or m.group(4) or "").lower()
    if not cur_raw:
        return None, None, None
    sal_min = _parse_salary_num(m.group(2))
    sal_max = _parse_salary_num(m.group(3)) if m.group(3) else None
    if sal_min is None:
        return None, None, None
    return sal_min, sal_max or sal_min, currency_map.get(cur_raw)


def _normalize_html_body(body: str) -> str:
    """Convert pasted HTML job alert emails into clean line-oriented text preserving links."""
    if "<a " not in body.lower() and "<br" not in body.lower() and "<p" not in body.lower():
        return body

    def _replace_anchor(match: re.Match[str]) -> str:
        href = unescape(match.group(1)).strip()
        label = re.sub(r"<[^>]+>", " ", match.group(2))
        label = re.sub(r"\s+", " ", unescape(label)).strip()
        return f"\n{label}\n{href}\n" if label else f"\n{href}\n"

    text = _HTML_ANCHOR_RE.sub(_replace_anchor, body)
    text = re.sub(r"</?(?:br|p|div|li|tr|h[1-6])\b[^>]*>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    return unescape(text)


def _is_salary_only_line(line: str) -> bool:
    if re.match(r"^(?:salary|gehalt|compensation|vergütung)\b", line, re.I):
        return True
    sal_min, _, cur = _extract_salary(line)
    return sal_min is not None and cur is not None and len(line) <= 60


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
        and not _is_salary_only_line(ln)
    ]
    if not cleaned:
        return fallback_title, "Unknown", ""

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

    tail = cleaned[-3:]
    if len(tail) == 2:
        title = tail[0]
        sub = [p.strip() for p in re.split(r"\s+[·•|\-—]\s+", tail[1]) if p.strip()]
        if len(sub) >= 2:
            return title, sub[0], sub[1]
        return title, tail[1], ""

    title, second, third = tail[0], tail[1], tail[2]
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
    if host.endswith(".ca"):
        return "CA"
    if host.endswith(".es"):
        return "ES"
    if host.endswith(".it"):
        return "IT"
    if host.endswith(".pl"):
        return "PL"
    if host.endswith(".com.au"):
        return "AU"
    return ""


def parse_job_alert(
    *,
    subject: str = "",
    sender: str = "",
    body: str = "",
    source_hint: str = "",
) -> dict[str, object]:
    """Parse a pasted job alert email (plain text or HTML) into NormalizedJob objects.

    Returns ``{"provider": str, "jobs": list[NormalizedJob]}``.
    """
    normalized_body = _normalize_html_body(body)
    valid_providers = (
        "linkedin",
        "xing",
        "stepstone",
        "indeed",
        "glassdoor",
        "monster",
        "wttj",
        "wellfound",
        "generic",
    )
    provider = (
        source_hint.strip().lower()
        if source_hint.strip()
        else detect_alert_provider(subject, sender, normalized_body)
    )
    if provider not in valid_providers:
        provider = detect_alert_provider(subject, sender, normalized_body)

    lines = normalized_body.splitlines()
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
            sal_min, sal_max, sal_cur = _extract_salary(
                " ".join([*context, *snippet_lines, title])
            )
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
                    salary_min=sal_min,
                    salary_max=sal_max,
                    salary_currency=sal_cur,
                    description=description[:8000],
                    requirements=[],
                    posted_at=now,
                )
            )
        context = []

    return {"provider": provider, "jobs": jobs}
