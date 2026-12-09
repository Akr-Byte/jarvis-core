"""Dependency-free API-key primitives shared by Jarvis services."""

from __future__ import annotations

import hashlib
import hmac
import secrets

DEFAULT_KEY_BYTES = 32
MIN_KEY_BYTES = 16


def generate_api_key(prefix: str = "", *, num_bytes: int = DEFAULT_KEY_BYTES) -> str:
    """Generate a URL-safe random API key with an optional operator prefix."""
    if num_bytes < MIN_KEY_BYTES:
        raise ValueError(f"num_bytes must be >= {MIN_KEY_BYTES}")
    return f"{prefix}{secrets.token_urlsafe(num_bytes)}"


def hash_api_key(raw_key: str) -> str:
    """Return the hex SHA-256 digest of a raw API key."""
    if not raw_key:
        raise ValueError("raw API key cannot be empty")
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def keys_equal(left: str | None, right: str | None) -> bool:
    """Constant-time comparison for credentials; missing values never match."""
    if left is None or right is None:
        return False
    return hmac.compare_digest(left, right)


def hmac_sha256_hex(secret: str | bytes, payload: bytes | str) -> str:
    """Return the hex HMAC-SHA256 of ``payload`` under ``secret``."""
    key = secret.encode("utf-8") if isinstance(secret, str) else secret
    body = payload.encode("utf-8") if isinstance(payload, str) else payload
    return hmac.new(key, body, hashlib.sha256).hexdigest()


def sign_hmac_sha256(
    secret: str | bytes, payload: bytes | str, *, prefix: str = "sha256="
) -> str:
    """Return a ``prefix``-ed hex HMAC-SHA256 signature for outbound webhooks."""
    return f"{prefix}{hmac_sha256_hex(secret, payload)}"


def verify_hmac_sha256(
    secret: str | bytes,
    payload: bytes | str,
    signature: str | None,
    *,
    prefix: str = "sha256=",
) -> bool:
    """Verify a hex HMAC-SHA256 ``signature`` over the exact payload.

    Fails closed: an empty secret or a missing/mismatching signature never
    verifies. When ``prefix`` is non-empty the signature must carry it
    (e.g. WhatsApp's ``sha256=<hex>`` header); hex comparison is
    case-insensitive and constant-time.
    """
    if not secret or not signature:
        return False
    normalized = signature.strip()
    if prefix:
        if not normalized.startswith(prefix):
            return False
        normalized = normalized[len(prefix) :]
    expected = hmac_sha256_hex(secret, payload)
    return hmac.compare_digest(expected, normalized.casefold())


__all__ = [
    "DEFAULT_KEY_BYTES",
    "MIN_KEY_BYTES",
    "generate_api_key",
    "hash_api_key",
    "hmac_sha256_hex",
    "keys_equal",
    "sign_hmac_sha256",
    "verify_hmac_sha256",
]
