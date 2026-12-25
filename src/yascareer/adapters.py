"""Authorized public job feed adapters with rate limiting, retries, and canonical URLs."""

from __future__ import annotations

import asyncio
import hashlib
import re
import time
import unicodedata
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import httpx

from yascareer.db import redact_sensitive, utc_now
from yascareer.netguard import UnsafeTargetError, check_url_literal, guarded_get, robots_allowed

ALLOWED_ADAPTER_TYPES = frozenset(
    {
        "arbeitnow",
        "remotive",
        "greenhouse",
        "manual",
        "bundesagentur",
        "feed",
        "personio",
        "lever",
        "jsonld",
        "ashby",
        "smartrecruiters",
        "workable",
        "adzuna",
        "jooble",
        "jobicy",
        "himalayas",
        "remoteok",
        "themuse",
    }
)
# Company-owned ATS feeds: the canonical copy of a job when an aggregator lists it too.
DIRECT_ATS_ADAPTERS = frozenset(
    {"greenhouse", "lever", "personio", "jsonld", "ashby", "smartrecruiters", "workable"}
)
# These return a company's complete open-role list, so a role missing from a fresh,
# non-truncated, non-empty fetch has been withdrawn.
COMPLETE_LISTING_ADAPTERS = DIRECT_ATS_ADAPTERS
_USER_AGENT = "YasCareer/0.1 (local-first job assistant; +https://github.com/Yasora-Labs/YasCareer)"
BUNDESAGENTUR_ENDPOINT = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v6/jobs"
BUNDESAGENTUR_API_KEY = "jobboerse-jobsuche"  # public, documented key (bundesAPI); not a secret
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


def normalize_posted_at(value: Any) -> str | None:
    """Normalize a job opening timestamp (epoch s/ms, RFC-2822, or ISO-8601) to ISO-8601 UTC."""
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        ts = float(value)
        if ts > 1e12:
            ts /= 1000.0
        if ts <= 0:
            return None
        try:
            return datetime.fromtimestamp(ts, tz=timezone.utc).replace(microsecond=0).isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    raw = str(value).strip()
    if not raw:
        return None
    if re.fullmatch(r"\d{9,13}", raw):
        return normalize_posted_at(int(raw))
    # Date-only YYYY-MM-DD stays date-only so callers know no time-of-day was given
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        return raw
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()
    except (TypeError, ValueError):
        return raw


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


_LEGAL_SUFFIXES = frozenset(
    {
        "gmbh", "mbh", "ag", "se", "kg", "ug", "ohg", "gbr", "ltd", "limited", "inc",
        "incorporated", "llc", "llp", "corp", "corporation", "co", "bv", "nv", "sa",
        "sas", "srl", "plc", "ab", "oy", "as",
    }
)  # fmt: skip
_GENDER_MARKER = re.compile(
    r"[\(\[]\s*(?:m|w|f|d|x|gn|all genders|mwd|mfd)(?:\s*[/|,*:-]\s*(?:m|w|f|d|x|gn|\*))*\s*[\)\]]"
    r"|\b(?:m\s*/\s*[wfd](?:\s*/\s*[dxm])?)\b",
    re.IGNORECASE,
)
_CITY_ALIASES = {
    "munich": "muenchen",
    "cologne": "koeln",
    "nuremberg": "nuernberg",
    "vienna": "wien",
    "zurich": "zuerich",
    "frankfurt am main": "frankfurt",
}


def _fold(text: str) -> str:
    """Lowercase, transliterate German umlauts, strip remaining accents."""
    lowered = text.lower()
    for src, dst in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        lowered = lowered.replace(src, dst)
    decomposed = unicodedata.normalize("NFKD", lowered)
    return decomposed.encode("ascii", "ignore").decode("ascii")


def _tokens(text: str) -> list[str]:
    return re.sub(r"[^a-z0-9]+", " ", text).split()


def normalize_company(company: str) -> str:
    tokens = _tokens(_fold(company))
    while len(tokens) > 1 and tokens[-1] in _LEGAL_SUFFIXES:
        tokens.pop()
    return " ".join(tokens)


def normalize_title(title: str) -> str:
    return " ".join(_tokens(_GENDER_MARKER.sub(" ", _fold(title))))


def normalize_location(location: str) -> str:
    """Reduce a location to its first place name ("Berlin, Germany" -> "berlin")."""
    folded = re.sub(r"\([^)]*\)", " ", _fold(location))
    first = re.split(r"[,/;|]| - ", folded, maxsplit=1)[0]
    place = " ".join(_tokens(first))
    return _CITY_ALIASES.get(place, place)


def compute_dedupe_key(company: str, title: str, location: str) -> str:
    """Compute stable normalized hash of (company, title, location) for cross-source dedupe."""
    norm = "|".join(
        (normalize_company(company), normalize_title(title), normalize_location(location))
    )
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:24]


def adapter_priority(adapter_type: str | None) -> int:
    """Canonical-record priority: direct company ATS (2) beats aggregators/manual (1)."""
    return 2 if adapter_type in DIRECT_ATS_ADAPTERS else 1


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
    checks = (
        ("en", r"\b(english|englisch)\b"),
        ("de", r"\b(german|deutsch)\b"),
        ("fr", r"\b(french|français|francais|französisch)\b"),
        ("nl", r"\b(dutch|nederlands|niederländisch)\b"),
        ("es", r"\b(spanish|español|espanol|spanisch)\b"),
        ("it", r"\b(italian|italiano|italienisch)\b"),
        ("pl", r"\b(polish|polski|polnisch)\b"),
        ("sv", r"\b(swedish|svenska|schwedisch)\b"),
        ("pt", r"\b(portuguese|português|portugiesisch)\b"),
    )
    for code, pat in checks:
        if re.search(pat, lower):
            langs.append(code)
    if not langs and lower:
        langs.append("en")
    return langs


_COUNTRY_MARKERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "DE",
        (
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
            "düsseldorf",
            "leipzig",
            "nuremberg",
            "nürnberg",
        ),
    ),
    ("AT", ("austria", "österreich", "vienna", "wien", "graz", "salzburg")),
    (
        "CH",
        (
            "switzerland",
            "schweiz",
            "suisse",
            "zurich",
            "zürich",
            "geneva",
            "genève",
            "basel",
            "bern",
            "lausanne",
            "zug",
            "winterthur",
            "lucerne",
            "luzern",
        ),
    ),
    ("NL", ("netherlands", "nederland", "amsterdam", "rotterdam", "utrecht", "eindhoven")),
    ("BE", ("belgium", "belgique", "brussels", "bruxelles", "antwerp", "ghent")),
    ("FR", ("france", "paris", "lyon", "marseille", "toulouse", "bordeaux", "nantes")),
    ("IE", ("ireland", "dublin", "cork", "galway")),
    ("UK", ("united kingdom", "london", "manchester", "edinburgh", "bristol", "cambridge")),
    ("SE", ("sweden", "stockholm", "gothenburg", "malmö")),
    ("NO", ("norway", "oslo", "bergen")),
    ("DK", ("denmark", "copenhagen", "aarhus")),
    ("FI", ("finland", "helsinki", "tampere")),
    ("ES", ("spain", "españa", "madrid", "barcelona", "valencia", "malaga")),
    ("PT", ("portugal", "lisbon", "lisboa", "porto")),
    ("IT", ("italy", "italia", "milan", "milano", "rome", "roma", "turin")),
    ("PL", ("poland", "polska", "warsaw", "krakow", "kraków", "wroclaw", "gdansk")),
    ("CZ", ("czech", "czechia", "prague", "praha", "brno")),
    ("HU", ("hungary", "budapest")),
    ("RO", ("romania", "bucharest", "cluj")),
    ("CA", ("canada", "toronto", "vancouver", "montreal", "ottawa")),
    ("AU", ("australia", "sydney", "melbourne", "brisbane")),
    ("NZ", ("new zealand", "auckland", "wellington")),
    ("US", ("united states", "usa", "san francisco", "new york", "seattle", "austin", "boston")),
)


COUNTRY_ALIASES: dict[str, str] = {
    "de": "DE",
    "deu": "DE",
    "ger": "DE",
    "germany": "DE",
    "deutschland": "DE",
    "bundesrepublik deutschland": "DE",
    "at": "AT",
    "aut": "AT",
    "austria": "AT",
    "österreich": "AT",
    "oesterreich": "AT",
    "ch": "CH",
    "che": "CH",
    "switzerland": "CH",
    "schweiz": "CH",
    "suisse": "CH",
    "svizzera": "CH",
    "uk": "UK",
    "gb": "UK",
    "gbr": "UK",
    "united kingdom": "UK",
    "great britain": "UK",
    "britain": "UK",
    "england": "UK",
    "scotland": "UK",
    "wales": "UK",
    "us": "US",
    "usa": "US",
    "u.s.": "US",
    "u.s.a.": "US",
    "united states": "US",
    "united states of america": "US",
    "america": "US",
    "nl": "NL",
    "nld": "NL",
    "netherlands": "NL",
    "the netherlands": "NL",
    "holland": "NL",
    "nederland": "NL",
    "be": "BE",
    "bel": "BE",
    "belgium": "BE",
    "belgique": "BE",
    "belgië": "BE",
    "belgie": "BE",
    "fr": "FR",
    "fra": "FR",
    "france": "FR",
    "es": "ES",
    "esp": "ES",
    "spain": "ES",
    "españa": "ES",
    "espana": "ES",
    "pt": "PT",
    "prt": "PT",
    "portugal": "PT",
    "it": "IT",
    "ita": "IT",
    "italy": "IT",
    "italia": "IT",
    "pl": "PL",
    "pol": "PL",
    "poland": "PL",
    "polska": "PL",
    "ie": "IE",
    "irl": "IE",
    "ireland": "IE",
    "se": "SE",
    "swe": "SE",
    "sweden": "SE",
    "sverige": "SE",
    "no": "NO",
    "nor": "NO",
    "norway": "NO",
    "norge": "NO",
    "dk": "DK",
    "dnk": "DK",
    "denmark": "DK",
    "danmark": "DK",
    "fi": "FI",
    "fin": "FI",
    "finland": "FI",
    "suomi": "FI",
    "cz": "CZ",
    "cze": "CZ",
    "czechia": "CZ",
    "czech republic": "CZ",
    "česko": "CZ",
    "cesko": "CZ",
    "hu": "HU",
    "hun": "HU",
    "hungary": "HU",
    "magyarország": "HU",
    "magyarorszag": "HU",
    "ro": "RO",
    "rou": "RO",
    "romania": "RO",
    "românia": "RO",
    "ca": "CA",
    "can": "CA",
    "canada": "CA",
    "au": "AU",
    "aus": "AU",
    "australia": "AU",
    "nz": "NZ",
    "nzl": "NZ",
    "new zealand": "NZ",
    "eu": "EU",
    "europe": "EU",
    "european union": "EU",
    "emea": "EU",
    "global": "GLOBAL",
    "worldwide": "GLOBAL",
    "anywhere": "GLOBAL",
    "remote worldwide": "GLOBAL",
    "international": "GLOBAL",
}


def normalize_country(value: str | None) -> str:
    """Normalize common country names, local names, and aliases to YasCareer ISO codes."""
    raw = re.sub(r"\s+", " ", (value or "").strip())
    if not raw:
        return ""
    lower = raw.lower()
    if lower in COUNTRY_ALIASES:
        return COUNTRY_ALIASES[lower]
    paren = re.match(r"^(.*?)\s*\(([A-Za-z]{2,6})\)$", raw)
    if paren:
        inner = paren.group(2).lower()
        outer = paren.group(1).strip().lower()
        if inner in COUNTRY_ALIASES:
            return COUNTRY_ALIASES[inner]
        if outer in COUNTRY_ALIASES:
            return COUNTRY_ALIASES[outer]
    return raw.upper()


def _infer_country(location: str) -> str:
    lower = location.lower()
    for code, tokens in _COUNTRY_MARKERS:
        if any(tok in lower for tok in tokens):
            return code
    if re.search(r"\buk\b", lower):
        return "UK"
    if "worldwide" in lower or "anywhere" in lower or "global" in lower:
        return "GLOBAL"
    if "europe" in lower or "eu" == lower.strip() or "emea" in lower:
        return "EU"
    return ""


class RateLimitedError(RuntimeError):
    """A host kept answering HTTP 429; surfaced cleanly instead of hammering it."""

    def __init__(self, host: str, retry_after: float | None = None) -> None:
        self.host = host
        self.retry_after = retry_after
        wait = f" Try again in about {int(retry_after) + 1}s." if retry_after else ""
        super().__init__(f"{host} is rate limiting requests (HTTP 429).{wait}")


class FeedFormatError(ValueError):
    """The response was reachable but is not the feed format this adapter expects."""


class DomainRateLimiter:
    """Polite per-domain spacing: at most one request per ``min_interval`` seconds per host."""

    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[Any]] | None = None,
    ) -> None:
        self._clock = clock
        self._sleep = sleep
        self._next_slot: dict[str, float] = {}

    async def wait(self, host: str, min_interval: float) -> None:
        now = self._clock()
        slot = max(now, self._next_slot.get(host, 0.0))
        self._next_slot[host] = slot + max(0.0, min_interval)
        delay = slot - now
        if delay > 0:
            await (self._sleep or asyncio.sleep)(delay)


DEFAULT_LIMITER = DomainRateLimiter()


def _retry_after_seconds(resp: httpx.Response) -> float | None:
    raw = resp.headers.get("retry-after")
    if not raw:
        return None
    try:
        return max(0.0, float(raw))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        return None
    return max(0.0, when.timestamp() - time.time())


def request_headers(adapter_type: str) -> dict[str, str]:
    """Static request headers an adapter needs (public API key, Accept)."""
    if adapter_type == "bundesagentur":
        return {"X-API-Key": BUNDESAGENTUR_API_KEY, "Accept": "application/json"}
    if adapter_type in ("feed", "personio"):
        return {"Accept": "application/rss+xml, application/atom+xml, application/xml, */*;q=0.5"}
    if adapter_type in (
        "arbeitnow",
        "remotive",
        "greenhouse",
        "lever",
        "ashby",
        "smartrecruiters",
        "workable",
        "adzuna",
        "jooble",
        "jobicy",
        "himalayas",
        "remoteok",
        "themuse",
    ):
        return {"Accept": "application/json"}
    return {}


async def fetch_with_retry(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    conditional: dict[str, Any] | None = None,
    rate_limit_seconds: float = 2.0,
    max_attempts: int = 3,
    max_backoff: float = 10.0,
    client: httpx.AsyncClient | None = None,
    limiter: DomainRateLimiter | None = None,
    sleep: Callable[[float], Awaitable[Any]] | None = None,
) -> httpx.Response:
    """GET an authorized public endpoint politely."""
    host = urlparse(url).netloc.lower()
    if host in BLOCKED_DOMAINS:
        raise BlockedSourceError(f"Blocked source domain: {host}")
    do_sleep = sleep or asyncio.sleep

    send_headers = dict(headers or {})
    if conditional:
        if conditional.get("etag"):
            send_headers["If-None-Match"] = str(conditional["etag"])
        if conditional.get("last_modified"):
            send_headers["If-Modified-Since"] = str(conditional["last_modified"])

    owns_client = client is None
    if client is None:
        client = httpx.AsyncClient(timeout=15.0, headers={"User-Agent": _USER_AGENT})
    active_limiter = limiter or (DEFAULT_LIMITER if owns_client else None)
    last_exc: Exception | None = None
    try:
        for attempt in range(1, max_attempts + 1):
            try:
                if active_limiter is not None:
                    await active_limiter.wait(host, rate_limit_seconds)
                resp = await guarded_get(
                    client, url, check_dns=owns_client, headers=send_headers or None
                )
                if resp.status_code == 304:
                    return resp
                if resp.status_code == 429:
                    delay = _retry_after_seconds(resp)
                    if delay is None:
                        delay = rate_limit_seconds * attempt
                    if attempt == max_attempts or delay > max_backoff:
                        raise RateLimitedError(host, delay)
                    await do_sleep(delay)
                    continue
                if resp.status_code >= 500:
                    last_exc = httpx.HTTPStatusError(
                        f"HTTP {resp.status_code}", request=resp.request, response=resp
                    )
                    if attempt < max_attempts:
                        await do_sleep(min(0.5 * attempt, max_backoff))
                    continue
                resp.raise_for_status()
                return resp
            except UnsafeTargetError as exc:
                raise BlockedSourceError(str(exc)) from exc
            except httpx.HTTPStatusError:
                raise
            except httpx.HTTPError as exc:
                last_exc = exc
                if attempt < max_attempts:
                    await do_sleep(min(0.5 * attempt, max_backoff))
        raise last_exc or RuntimeError("fetch failed without an error")
    finally:
        if owns_client:
            await client.aclose()


async def fetch_json_with_retry(
    url: str,
    *,
    rate_limit_seconds: float = 2.0,
    max_attempts: int = 3,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Fetch JSON from an authorized public endpoint with polite rate limit and retries."""
    resp = await fetch_with_retry(
        url,
        rate_limit_seconds=rate_limit_seconds,
        max_attempts=max_attempts,
        client=client,
    )
    try:
        return resp.json()
    except ValueError as exc:
        raise FeedFormatError(f"{urlparse(url).netloc} did not return valid JSON") from exc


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
        posted_at = normalize_posted_at(item.get("created_at")) or utc_now()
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
        posted_at = normalize_posted_at(item.get("publication_date")) or utc_now()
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
                posted_at=posted_at,
            )
        )
    return results


def parse_greenhouse_payload(
    payload: dict[str, Any], board_token: str, limit: int = 50, company: str | None = None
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
        desc = _strip_html(unescape(str(item.get("content") or "")))
        company_name = str(company or item.get("company_name") or board_token).strip()
        results.append(
            NormalizedJob(
                external_id=str(item.get("id") or canonical),
                canonical_url=canonical,
                dedupe_key=compute_dedupe_key(company_name, title, location),
                title=title,
                company=company_name,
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
                posted_at=str(item.get("first_published") or item.get("updated_at") or utc_now()),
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


def _greenhouse_token(config: dict[str, Any]) -> str:
    token = str(config.get("board_token") or "").strip()
    if not token or not re.match(r"^[a-zA-Z0-9_-]+$", token):
        raise ValueError("Greenhouse adapter requires a valid board_token")
    return token


def resolve_source_url(
    adapter_type: str, config: dict[str, Any], *, limit: int | None = None
) -> str | None:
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
        token = _greenhouse_token(config)
        return f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"

    from yascareer import regional_adapters

    return regional_adapters.resolve_url(adapter_type, config, limit=limit)


async def validate_source_connection(
    adapter_type: str,
    config: dict[str, Any],
    *,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Validate source policy and connectivity without throwing unhandled errors."""
    try:
        url = resolve_source_url(adapter_type, config, limit=1)
    except BlockedSourceError as exc:
        return {"ok": False, "status": "blocked", "message": redact_sensitive(str(exc))}
    except ValueError as exc:
        return {"ok": False, "status": "invalid", "message": redact_sensitive(str(exc))}

    if url is None:
        return {"ok": True, "status": "manual", "message": "Manual local source ready."}
    if adapter_type == "jooble":
        return {"ok": True, "status": "ok", "message": "Jooble API endpoint configured."}

    owns_client = client is None
    if client is None:
        client = httpx.AsyncClient(timeout=8.0, headers={"User-Agent": _USER_AGENT})
    try:
        if adapter_type == "jsonld" and not await robots_allowed(
            client, url, check_dns=owns_client
        ):
            return {
                "ok": False,
                "status": "blocked",
                "message": "robots.txt does not allow fetching this page.",
            }
        resp = await guarded_get(
            client, url, check_dns=owns_client, headers=request_headers(adapter_type) or None
        )
        if resp.status_code == 429:
            return {
                "ok": False,
                "status": "rate_limited",
                "message": str(RateLimitedError(urlparse(url).netloc, _retry_after_seconds(resp))),
            }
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
    conditional: dict[str, Any] | None = None,
    page_adapter: Any | None = None,
    limiter: DomainRateLimiter | None = None,
    sleep: Callable[[float], Awaitable[Any]] | None = None,
) -> list[NormalizedJob]:
    """Fetch and normalize jobs for an authorized adapter type."""
    if adapter_type not in ALLOWED_ADAPTER_TYPES:
        raise BlockedSourceError(f"Unsupported or unauthorized adapter: {adapter_type}")
    if adapter_type == "manual":
        return []

    from yascareer import regional_adapters

    if adapter_type == "jsonld":
        return await regional_adapters.fetch_jsonld_jobs(
            config,
            limit=limit,
            rate_limit_seconds=rate_limit_seconds,
            client=client,
            page_adapter=page_adapter,
            limiter=limiter,
            sleep=sleep,
        )
    if adapter_type == "jooble":
        return await regional_adapters.fetch_jooble_jobs(
            config,
            limit=limit,
            rate_limit_seconds=rate_limit_seconds,
            client=client,
            limiter=limiter,
        )

    url = resolve_source_url(adapter_type, config, limit=limit)
    assert url is not None
    resp = await fetch_with_retry(
        url,
        headers=request_headers(adapter_type),
        conditional=conditional,
        rate_limit_seconds=rate_limit_seconds,
        client=client,
        limiter=limiter,
        sleep=sleep,
    )
    if conditional is not None:
        conditional["not_modified"] = resp.status_code == 304
        if resp.status_code == 304:
            return []
        conditional["etag"] = resp.headers.get("etag")
        conditional["last_modified"] = resp.headers.get("last-modified")

    host = urlparse(url).netloc

    def _json() -> Any:
        try:
            return resp.json()
        except ValueError as exc:
            raise FeedFormatError(f"{host} did not return valid JSON") from exc

    if adapter_type == "arbeitnow":
        return parse_arbeitnow_payload(_json(), limit=limit)
    if adapter_type == "remotive":
        return parse_remotive_payload(_json(), limit=limit)
    if adapter_type == "greenhouse":
        return parse_greenhouse_payload(
            _json(),
            board_token=_greenhouse_token(config),
            limit=limit,
            company=str(config.get("company_name") or "").strip() or None,
        )
    if adapter_type == "bundesagentur":
        return regional_adapters.parse_bundesagentur_payload(_json(), config, limit=limit)
    if adapter_type == "lever":
        return regional_adapters.parse_lever_payload(_json(), config, limit=limit)
    if adapter_type == "personio":
        return regional_adapters.parse_personio_xml(resp.content, config, limit=limit)
    if adapter_type == "feed":
        return regional_adapters.parse_feed(resp.content, config, feed_url=url, limit=limit)
    if adapter_type == "ashby":
        return regional_adapters.parse_ashby_payload(_json(), config, limit=limit)
    if adapter_type == "smartrecruiters":
        return regional_adapters.parse_smartrecruiters_payload(_json(), config, limit=limit)
    if adapter_type == "workable":
        return regional_adapters.parse_workable_payload(_json(), config, limit=limit)
    if adapter_type == "adzuna":
        return regional_adapters.parse_adzuna_payload(_json(), config, limit=limit)
    if adapter_type == "jobicy":
        return regional_adapters.parse_jobicy_payload(_json(), config, limit=limit)
    if adapter_type == "himalayas":
        return regional_adapters.parse_himalayas_payload(_json(), config, limit=limit)
    if adapter_type == "remoteok":
        return regional_adapters.parse_remoteok_payload(_json(), config, limit=limit)
    if adapter_type == "themuse":
        return regional_adapters.parse_themuse_payload(_json(), config, limit=limit)
    return []
