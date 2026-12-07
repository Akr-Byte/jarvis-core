"""Small HTTP header primitives shared by Jarvis services."""

from __future__ import annotations

import hashlib
import re
import secrets

SAFE_REQUEST_ID_PATTERN = re.compile(r"[A-Za-z0-9._:@/-]{1,128}")

TRACEPARENT_HEADER = "traceparent"
_TRACEPARENT_RE = re.compile(
    r"^(?P<version>[0-9a-fA-F]{2})-"
    r"(?P<trace_id>[0-9a-fA-F]{32})-"
    r"(?P<span_id>[0-9a-fA-F]{16})-"
    r"(?P<flags>[0-9a-fA-F]{2})$"
)


def bearer_token(value: str | None) -> str | None:
    """Extract a bearer credential, tolerating case and surrounding space."""
    if not value:
        return None
    match = re.match(r"(?i)^Bearer\s+(.+)$", value.strip())
    if not match:
        return None
    token = match.group(1).strip()
    return token or None


def safe_request_id(
    value: str | None,
    *,
    pattern: re.Pattern[str] = SAFE_REQUEST_ID_PATTERN,
    max_length: int = 128,
    fallback: str | None = None,
) -> str | None:
    """Return an echo-safe request id or ``fallback`` when it is unsafe."""
    if not value:
        return fallback
    candidate = value.strip()
    if len(candidate) <= max_length and pattern.fullmatch(candidate):
        return candidate
    return fallback


def safe_traceparent(value: str | None) -> str | None:
    """Validate and canonicalize a caller-supplied W3C ``traceparent``.

    Caller-controlled headers must not be echoed verbatim: only the canonical
    55-character form with non-zero ids (and a version other than the reserved
    ``ff``) is accepted, returned lowercased; anything else yields ``None``.
    """
    if not value or len(value) != 55:
        return None
    match = _TRACEPARENT_RE.fullmatch(value)
    if match is None:
        return None
    version = match.group("version").casefold()
    if version == "ff":
        return None
    if not int(match.group("trace_id"), 16) or not int(match.group("span_id"), 16):
        return None
    return (
        f"{version}-"
        f"{match.group('trace_id').casefold()}-"
        f"{match.group('span_id').casefold()}-"
        f"{match.group('flags').casefold()}"
    )


def traceparent_for(
    trace_seed: str | None, *, explicit: str | None = None
) -> str | None:
    """Return the ``traceparent`` to send for one outbound HTTP request.

    An explicit, valid inbound trace context takes precedence. Otherwise a
    stable trace id is derived from ``trace_seed`` (e.g. a session or
    correlation id) so related requests share a trace, with a fresh span id
    per call. Returns ``None`` when neither is available.
    """
    provided = safe_traceparent(explicit)
    if provided is not None:
        return provided
    if not trace_seed:
        return None
    trace_id = hashlib.sha256(trace_seed.encode("utf-8")).hexdigest()[:32]
    if not int(trace_id, 16):
        trace_id = "0" * 31 + "1"
    span_id = secrets.token_hex(8)
    if not int(span_id, 16):
        span_id = "0" * 15 + "1"
    return f"00-{trace_id}-{span_id}-01"


__all__ = [
    "SAFE_REQUEST_ID_PATTERN",
    "TRACEPARENT_HEADER",
    "bearer_token",
    "safe_request_id",
    "safe_traceparent",
    "traceparent_for",
]
