"""Outbound request guard: blocks loopback/private targets (SSRF); bounded redirects and size."""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from collections.abc import Mapping
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx

MAX_RESPONSE_BYTES = 5 * 1024 * 1024
MAX_REDIRECTS = 3
_NAT64_WELL_KNOWN = ipaddress.ip_network("64:ff9b::/96")
_NAT64_LOCAL = ipaddress.ip_network("64:ff9b:1::/48")
_NON_CANONICAL_IPV4 = re.compile(
    r"^(?:0x[0-9a-f]+|0[0-7]+|\d+)(?:\.(?:0x[0-9a-f]+|0[0-7]+|\d+)){0,3}$",
    re.IGNORECASE,
)


class UnsafeTargetError(ValueError):
    """Raised when a URL points at a non-public network location."""


def _is_public(ip: ipaddress._BaseAddress) -> bool:
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        elif ip in _NAT64_WELL_KNOWN or ip in _NAT64_LOCAL:
            return False
    return ip.is_global and not ip.is_multicast


def check_url_literal(url: str) -> str:
    """Cheap, offline checks: http(s) only, no localhost names, no private IP literals."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise UnsafeTargetError("Only http(s) URLs with a host are allowed")
    host = parsed.hostname.lower().rstrip(".")
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        raise UnsafeTargetError(f"Host {host!r} is not a public address")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        if _NON_CANONICAL_IPV4.match(host):
            raise UnsafeTargetError(f"Non-canonical IPv4 address {host!r} is not allowed") from None
        return host
    if not _is_public(ip):
        raise UnsafeTargetError(f"Address {host} is not a public address")
    return host


async def check_url_resolved(url: str) -> None:
    """Literal checks plus DNS: every resolved address must be public."""
    host = check_url_literal(url)
    try:
        ipaddress.ip_address(host)
        return
    except ValueError:
        pass
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise UnsafeTargetError(f"Cannot resolve host {host!r}") from exc
    for info in infos:
        if not _is_public(ipaddress.ip_address(info[4][0])):
            raise UnsafeTargetError(f"Host {host!r} resolves to a non-public address")


async def guarded_get(
    client: httpx.AsyncClient,
    url: str,
    *,
    check_dns: bool = True,
    allow_private: bool = False,
    max_bytes: int = MAX_RESPONSE_BYTES,
    headers: Mapping[str, str] | None = None,
) -> httpx.Response:
    """GET with per-hop validation, manual redirects (http/https only) and a body size cap.

    Extra ``headers`` (API key, conditional validators) are only sent to the original host,
    never to a host reached through a redirect.

    shortcut: DNS is checked before connecting, not pinned to the connection, so a rebinding
    resolver could still race it; upgrade by connecting to the validated IP if that matters.
    """
    current = url
    origin_host = (urlparse(url).hostname or "").lower()
    for _ in range(MAX_REDIRECTS + 1):
        if not allow_private:
            await (check_url_resolved(current) if check_dns else _noop(check_url_literal, current))
        hop_headers = headers if (urlparse(current).hostname or "").lower() == origin_host else None
        async with client.stream(
            "GET", current, headers=hop_headers, follow_redirects=False
        ) as resp:
            if resp.is_redirect and resp.headers.get("location"):
                current = urljoin(current, resp.headers["location"])
                continue
            body = bytearray()
            async for chunk in resp.aiter_bytes():
                body.extend(chunk)
                if len(body) > max_bytes:
                    raise UnsafeTargetError("Response too large")
            headers = {
                k: v
                for k, v in resp.headers.items()
                if k.lower() not in ("content-encoding", "content-length", "transfer-encoding")
            }
            return httpx.Response(
                resp.status_code, headers=headers, content=bytes(body), request=resp.request
            )
    raise UnsafeTargetError("Too many redirects")


async def _noop(fn, arg):
    fn(arg)


async def robots_allowed(
    client: httpx.AsyncClient,
    url: str,
    *,
    user_agent: str = "YasCareer",
    check_dns: bool = True,
    allow_private: bool = False,
) -> bool:
    """Return True when the site's robots.txt permits fetching ``url`` for ``user_agent``.

    Follows RFC 9309: a missing robots.txt (4xx) allows access; an unreachable one (5xx,
    429, network failure) is treated as "disallow all" so we never fetch on a guess.
    """
    parsed = urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    try:
        resp = await guarded_get(
            client, robots_url, check_dns=check_dns, allow_private=allow_private, max_bytes=512_000
        )
    except (httpx.HTTPError, UnsafeTargetError):
        return False
    if resp.status_code == 429 or resp.status_code >= 500:
        return False
    if resp.status_code >= 400:
        return True
    parser = RobotFileParser()
    parser.parse(resp.text.splitlines())
    return parser.can_fetch(user_agent, url)
