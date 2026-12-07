"""SSRF-safe public URL validation for server-side fetching.

Promoted from the equivalent guards in AI Stack (web fetch tool) and Forge
(RAG ingestion), unified at the stricter Forge semantics: scheme/host/
credential checks, junk-hostname rejection, DNS resolution that fails
closed, and every resolved address must be a global (public) IP. Callers
that legitimately fetch private/loopback targets (tests, local dev) pass
``allow_private=True`` to skip DNS-based checks while keeping the
scheme/credential/metadata-hostname rules.
"""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

_METADATA_HOSTS = frozenset(
    {
        "metadata.google.internal",
        "metadata",
        "instance-data",
        "169.254.169.254",
    }
)


def validate_public_url(url: str, *, allow_private: bool = False) -> str:
    """Return ``url`` unchanged if it is safe to fetch, else raise ValueError."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("only http/https URLs are allowed")
    if parsed.username or parsed.password:
        raise ValueError("URL must not contain credentials")
    host = parsed.hostname or ""
    if not host:
        raise ValueError("URL host is required")
    host_l = host.lower().strip(".")
    if host_l in _METADATA_HOSTS:
        raise ValueError("URL host is not allowed")
    if allow_private:
        return url
    if (
        host_l == "localhost"
        or host_l.endswith(".localhost")
        or host_l.endswith(".local")
    ):
        raise ValueError("URL host is not allowed")
    try:
        port = parsed.port
    except ValueError as exc:
        # urlparse raises a bare ValueError for out-of-range/non-numeric ports.
        raise ValueError("URL port is invalid") from exc
    port = port or (443 if parsed.scheme == "https" else 80)
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, socket.gaierror, UnicodeError) as exc:
        # Fail closed: safety cannot be verified when resolution fails.
        raise ValueError(f"URL host cannot be resolved: {host}") from exc
    if not infos:
        raise ValueError(f"URL host cannot be resolved: {host}")
    for info in infos:
        sockaddr = info[4] if len(info) > 4 else None
        raw_addr = str(sockaddr[0]) if sockaddr else ""
        addr_text = raw_addr.split("%", 1)[0]  # strip IPv6 zone id
        try:
            addr = ipaddress.ip_address(addr_text)
        except ValueError as exc:
            raise ValueError("URL host is not allowed") from exc
        # Unwrap IPv4-mapped IPv6 so mapped-private targets are judged by
        # their IPv4 form on every supported Python version (3.12's
        # is_global does not reliably classify ::ffff:0:0/96).
        if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
            addr = addr.ipv4_mapped
        # is_global accepts multicast ranges; a fetch target must be a
        # unicast public address (Forge's SSRF validator blocked these).
        if addr.is_multicast or not addr.is_global:
            raise ValueError("URL host is not allowed")
    return url


def is_public_url(url: str, *, allow_private: bool = False) -> bool:
    """True when ``validate_public_url`` accepts ``url``."""
    try:
        validate_public_url(url, allow_private=allow_private)
    except ValueError:
        return False
    return True


__all__ = ["is_public_url", "validate_public_url"]
