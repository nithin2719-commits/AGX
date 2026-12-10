"""Unified SSRF protection, URL normalization, and redirect-safe HTTP fetching."""

from __future__ import annotations

import ipaddress
import posixpath
import socket
import urllib.error
import urllib.parse
import urllib.request
from typing import Iterable


DANGEROUS_SCHEMES = frozenset({
    "file",
    "javascript",
    "data",
    "vbscript",
    "chrome",
    "chrome-extension",
    "about",
    "blob",
    "filesystem",
    "ftp",
    "gopher",
})

ALLOWED_HTTP_SCHEMES = frozenset({"http", "https"})

_CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")


def embedded_ipv4(ip: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    """Extract embedded IPv4 from NAT64 (64:ff9b::/96), 6to4, Teredo, or IPv4-mapped IPv6."""
    if ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    if ip.sixtofour is not None:
        return ip.sixtofour
    if ip.teredo is not None:
        return ip.teredo[1]
    packed = ip.packed
    if packed[:12] == b"\x00\x64\xff\x9b" + b"\x00" * 8:
        return ipaddress.IPv4Address(packed[12:])
    return None


def is_public_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Return True only when an IP address is globally routable."""
    if isinstance(ip, ipaddress.IPv6Address):
        v4 = embedded_ipv4(ip)
        if v4 is not None and not is_public_ip(v4):
            return False
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    ):
        return False
    if isinstance(ip, ipaddress.IPv4Address) and ip in _CGNAT_NET:
        return False
    if hasattr(ip, "is_site_local") and ip.is_site_local:
        return False
    return True


def disguised_ipv4(host: str) -> ipaddress.IPv4Address | None:
    """Parse decimal, hex, octal, or short IPv4 notations such as 2130706433 or 0x7f000001."""
    clean = (host or "").strip().strip("[]")
    if not clean:
        return None
    if clean.isdigit():
        num = int(clean, 10)
        if 0 <= num <= 0xFFFFFFFF:
            return ipaddress.IPv4Address(num)
    if clean.lower().startswith("0x"):
        try:
            num = int(clean, 16)
            if 0 <= num <= 0xFFFFFFFF:
                return ipaddress.IPv4Address(num)
        except ValueError:
            pass
    parts = clean.split(".")
    if 1 < len(parts) <= 4 and all(parts):
        try:
            vals = [int(p, 0) for p in parts]
        except ValueError:
            return None
        if any(v < 0 for v in vals):
            return None
        # BSD inet_aton forms: a.b, a.b.c, a.b.c.d
        if len(vals) == 2 and vals[0] <= 0xFF and vals[1] <= 0xFFFFFF:
            return ipaddress.IPv4Address((vals[0] << 24) | vals[1])
        if len(vals) == 3 and vals[0] <= 0xFF and vals[1] <= 0xFF and vals[2] <= 0xFFFF:
            return ipaddress.IPv4Address((vals[0] << 24) | (vals[1] << 16) | vals[2])
        if len(vals) == 4 and all(v <= 0xFF for v in vals):
            return ipaddress.IPv4Address((vals[0] << 24) | (vals[1] << 16) | (vals[2] << 8) | vals[3])
    return None


def is_public_host(host: str) -> bool:
    """Verify host contains no @ userinfo confusion and resolves strictly to public IPs."""
    raw = (host or "").strip()
    if not raw or "@" in raw or any(ch.isspace() for ch in raw):
        return False
    clean = raw.strip("[]")
    if clean.lower() in {"localhost", "localhost.localdomain", "ip6-localhost"}:
        return False
    if clean.lower().endswith(".local") or clean.lower().endswith(".internal"):
        return False
    v4_alias = disguised_ipv4(clean)
    if v4_alias is not None:
        return is_public_ip(v4_alias)
    try:
        ip = ipaddress.ip_address(clean)
        return is_public_ip(ip)
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(clean, None, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return False
    if not infos:
        return False
    for info in infos:
        addr = info[4][0].split("%", 1)[0]
        try:
            ip = ipaddress.ip_address(addr)
        except ValueError:
            return False
        if not is_public_ip(ip):
            return False
    return True


def is_dangerous_scheme(url: str) -> bool:
    """Return True if URL uses a non-HTTP scheme such as file://, javascript:, or data:."""
    scheme = urllib.parse.urlsplit((url or "").strip()).scheme.lower()
    if not scheme:
        return False
    if scheme in DANGEROUS_SCHEMES:
        return True
    return scheme not in ALLOWED_HTTP_SCHEMES


def normalize_url_path(url: str) -> str:
    """Resolve dot segments cleanly inside a URL path for canonical security matching."""
    parts = urllib.parse.urlsplit(url or "")
    decoded_path = urllib.parse.unquote(parts.path or "/")
    norm = posixpath.normpath(decoded_path)
    if decoded_path.endswith("/") and not norm.endswith("/"):
        norm += "/"
    if not norm.startswith("/"):
        norm = "/" + norm
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, norm, parts.query, parts.fragment))


def validate_http_url(url: str, *, allow_local: bool = False) -> tuple[bool, str]:
    """Validate scheme, host userinfo absence, and public IP resolution."""
    raw = (url or "").strip()
    if not raw:
        return False, "empty URL"
    parts = urllib.parse.urlsplit(raw)
    scheme = (parts.scheme or "").lower()
    if scheme not in ALLOWED_HTTP_SCHEMES:
        return False, f"disallowed URL scheme: {scheme or 'none'}"
    if not parts.netloc:
        return False, "missing host"
    if "@" in parts.netloc or parts.username or parts.password:
        return False, "userinfo in URL is disallowed"
    host = parts.hostname or ""
    if not host:
        return False, "missing hostname"
    if allow_local:
        return True, ""
    if not is_public_host(host):
        return False, f"non-public or unresolvable host: {host}"
    return True, ""


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Reject automatic redirects so every hop can be SSRF-validated explicitly."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError(f"blocked automatic HTTP redirect ({code}) to {newurl}")


def http_fetch_public(
    url: str,
    *,
    timeout: float = 15.0,
    max_bytes: int = 2_000_000,
    max_hops: int = 4,
    headers: dict[str, str] | None = None,
    allowed_statuses: Iterable[int] = (200, 201, 202, 204),
) -> tuple[int, dict[str, str], bytes, str]:
    """Fetch an HTTP/HTTPS URL over public hosts only, re-validating each redirect hop."""
    current = (url or "").strip()
    allowed = set(allowed_statuses)
    opener = urllib.request.build_opener(NoRedirectHandler())
    req_headers = {"User-Agent": "AGX/4.0"}
    if headers:
        req_headers.update(headers)

    for _hop in range(max(1, int(max_hops)) + 1):
        ok, err = validate_http_url(current, allow_local=False)
        if not ok:
            raise ValueError(err)
        req = urllib.request.Request(current, headers=req_headers, method="GET")
        try:
            with opener.open(req, timeout=timeout) as resp:
                status = int(getattr(resp, "status", 200))
                resp_headers = {k.lower(): v for k, v in resp.headers.items()}
                body = resp.read(max_bytes + 1)
                if len(body) > max_bytes:
                    raise ValueError(f"response exceeded max_bytes={max_bytes}")
                if allowed and status not in allowed:
                    raise urllib.error.HTTPError(current, status, f"unexpected status {status}", resp.headers, None)
                return status, resp_headers, body, current
        except urllib.error.HTTPError as exc:
            if exc.code in (301, 302, 303, 307, 308):
                loc = exc.headers.get("Location") if exc.headers else None
                if not loc:
                    raise ValueError("redirect missing Location header") from exc
                current = urllib.parse.urljoin(current, loc)
                continue
            raise
    raise ValueError(f"exceeded max redirect hops ({max_hops})")
