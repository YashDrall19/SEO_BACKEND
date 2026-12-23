"""
SSRF protection and IP-pinned outbound HTTP client.

Protects website crawling, WordPress publishing, webhook delivery, and backlink verification
against private network access, cloud metadata endpoints, URL credential injection,
open redirects, and DNS-rebinding attacks.
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx
from django.conf import settings
from django.core.exceptions import ValidationError

FORBIDDEN_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata",
        "metadata.google.internal",
        "metadata.goog",
        "169.254.169.254",
        "fd00:ec2::254",
    }
)

FORBIDDEN_SUFFIXES = (".local", ".internal", ".localhost", ".localdomain")

CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")
LINK_LOCAL_V4 = ipaddress.ip_network("169.254.0.0/16")
LINK_LOCAL_V6 = ipaddress.ip_network("fe80::/10")
ULA_V6 = ipaddress.ip_network("fc00::/7")


class SSRFProtectionError(ValidationError):
    """Raised when an outbound URL violates SSRF security rules."""


@dataclass(frozen=True)
class ValidatedTarget:
    url: str
    scheme: str
    hostname: str
    port: int
    path_and_query: str
    resolved_ip: str
    all_ips: tuple[str, ...]


@dataclass(frozen=True)
class SafeHTTPResponse:
    status_code: int
    headers: dict[str, str]
    content: bytes
    final_url: str

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")

    def json(self) -> Any:
        import json

        return json.loads(self.text)


def is_forbidden_ip(ip_str: str) -> bool:
    """Return True if the IP is private, loopback, link-local, CGNAT, reserved, or metadata."""
    try:
        ip_obj = ipaddress.ip_address(ip_str)
    except ValueError:
        return True

    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped

    if (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
        or not ip_obj.is_global
    ):
        return True

    if isinstance(ip_obj, ipaddress.IPv4Address):
        if ip_obj in CGNAT_NETWORK or ip_obj in LINK_LOCAL_V4:
            return True
    else:
        if ip_obj in LINK_LOCAL_V6 or ip_obj in ULA_V6:
            return True

    return False


def _resolve_host_ips(hostname: str, port: int) -> tuple[str, ...]:
    try:
        addr_info = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise SSRFProtectionError(f"Unable to resolve hostname '{hostname}'.") from exc

    ips: list[str] = []
    for _family, _socktype, _proto, _canonname, sockaddr in addr_info:
        ip_str = sockaddr[0]
        # Strip IPv6 zone index if present
        if "%" in ip_str:
            ip_str = ip_str.split("%", 1)[0]
        if ip_str not in ips:
            ips.append(ip_str)

    if not ips:
        raise SSRFProtectionError(f"No IP addresses resolved for '{hostname}'.")

    for ip_str in ips:
        if is_forbidden_ip(ip_str):
            raise SSRFProtectionError(
                "Outbound connection to a non-public IP address is blocked."
            )

    return tuple(ips)


def validate_public_url(url: str, *, allow_http: bool = False) -> ValidatedTarget:
    """
    Validate that a user-controlled URL targets a public HTTP(S) host without embedded
    credentials or private/loopback/metadata IP resolution.
    """
    if not url or not isinstance(url, str):
        raise SSRFProtectionError("URL must be a non-empty string.")

    url = url.strip()
    if any(ch.isspace() for ch in url):
        raise SSRFProtectionError("URL must not contain whitespace.")

    parsed = urlsplit(url)
    scheme = (parsed.scheme or "").lower()
    allowed_schemes = {"https", "http"} if allow_http else {"https"}
    if scheme not in allowed_schemes:
        allowed_label = "HTTP/HTTPS" if allow_http else "HTTPS"
        raise SSRFProtectionError(f"Only {allowed_label} URLs are permitted.")

    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise SSRFProtectionError("Credentials in URLs are not permitted.")

    hostname = (parsed.hostname or "").lower().rstrip(".")
    if not hostname:
        raise SSRFProtectionError("URL must include a valid hostname.")

    if hostname in FORBIDDEN_HOSTNAMES or hostname.endswith(FORBIDDEN_SUFFIXES):
        raise SSRFProtectionError(f"Host '{hostname}' is not allowed.")

    port = parsed.port or (443 if scheme == "https" else 80)
    if port not in (80, 443):
        raise SSRFProtectionError("Only standard HTTP/HTTPS ports (80, 443) are permitted.")

    # Direct IP literal check before DNS resolution
    try:
        ipaddress.ip_address(hostname)
        if is_forbidden_ip(hostname):
            raise SSRFProtectionError("Direct private or reserved IP URLs are blocked.")
        resolved_ips = (hostname,)
    except ValueError:
        resolved_ips = _resolve_host_ips(hostname, port)

    path = parsed.path or "/"
    path_and_query = urlunsplit(("", "", path, parsed.query, ""))

    return ValidatedTarget(
        url=url,
        scheme=scheme,
        hostname=hostname,
        port=port,
        path_and_query=path_and_query,
        resolved_ip=resolved_ips[0],
        all_ips=resolved_ips,
    )


def _format_ip_host(ip_str: str) -> str:
    return f"[{ip_str}]" if ":" in ip_str else ip_str


def ssrf_safe_request(
    method: str,
    url: str,
    *,
    allow_http: bool = False,
    allow_redirects: bool = False,
    max_redirects: int = 3,
    check_redirect: Callable[[str], None] | None = None,
    timeout: float | None = None,
    max_bytes: int | None = None,
    headers: dict[str, str] | None = None,
    content: bytes | str | None = None,
    json: Any = None,
    client_factory: Any = None,
) -> SafeHTTPResponse:
    """
    Execute an outbound HTTP(S) request with SSRF validation, IP-pinning against
    DNS rebinding, disabled or re-validated redirects, timeouts, and response size caps.
    """
    timeout_val = timeout or getattr(settings, "OUTBOUND_HTTP_TIMEOUT_SECONDS", 15)
    max_bytes_val = max_bytes or getattr(settings, "MAX_CRAWL_RESPONSE_BYTES", 2 * 1024 * 1024)

    current_url = url
    redirects_remaining = max_redirects

    while True:
        target = validate_public_url(current_url, allow_http=allow_http)
        ip_host = _format_ip_host(target.resolved_ip)
        pinned_url = f"{target.scheme}://{ip_host}:{target.port}{target.path_and_query}"

        req_headers = {"Host": target.hostname, "User-Agent": "RankPilotBot/1.0"}
        if headers:
            req_headers.update(headers)

        extensions = {"sni_hostname": target.hostname} if target.scheme == "https" else {}

        client_kwargs = {
            "timeout": timeout_val,
            "follow_redirects": False,
            "verify": True,
            "trust_env": False,
        }

        def _execute(client: httpx.Client) -> SafeHTTPResponse | str:
            with client.stream(
                method.upper(),
                pinned_url,
                headers=req_headers,
                content=content,
                json=json,
                extensions=extensions,
            ) as resp:
                if resp.status_code in (301, 302, 303, 307, 308):
                    if not allow_redirects:
                        raise SSRFProtectionError("HTTP redirects are not allowed for this request.")
                    location = resp.headers.get("location")
                    if not location:
                        raise SSRFProtectionError("Redirect response missing Location header.")
                    return urljoin(current_url, location)

                chunks: list[bytes] = []
                total = 0
                for chunk in resp.iter_bytes():
                    total += len(chunk)
                    if total > max_bytes_val:
                        raise SSRFProtectionError(
                            f"Response exceeded maximum permitted size ({max_bytes_val} bytes)."
                        )
                    chunks.append(chunk)

                return SafeHTTPResponse(
                    status_code=resp.status_code,
                    headers={k.lower(): v for k, v in resp.headers.items()},
                    content=b"".join(chunks),
                    final_url=current_url,
                )

        if client_factory is not None:
            with client_factory(**client_kwargs) as client:
                result = _execute(client)
        else:
            with httpx.Client(**client_kwargs) as client:
                result = _execute(client)

        if isinstance(result, str):
            if redirects_remaining <= 0:
                raise SSRFProtectionError("Too many HTTP redirects.")
            redirects_remaining -= 1
            if check_redirect:
                check_redirect(result)
            current_url = result
            continue

        return result
