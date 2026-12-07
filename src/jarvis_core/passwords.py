"""PBKDF2 password hashing shared by Jarvis services.

Canonical format (v1): ``pbkdf2$<iterations>$<base64 salt>$<base64 digest>``
with a 16-byte random salt and a 32-byte SHA-256 digest. Verification also
accepts the legacy formats still present in service databases:

- ``pbkdf2$<iterations>$<base64 salt>$<base64 digest>`` (previous canonical,
  identical layout - handled by the same path)
- ``pbkdf2$<hex salt>$<hex digest>`` at a fixed 200_000 iterations (Forge
  legacy; the salt participates as its stored hex *string* bytes)
- a bare lowercase SHA-256 hex digest (Forge pre-PBKDF2 legacy)

New hashes always use the canonical format. Verification never raises:
malformed stored values simply do not match.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets

DEFAULT_ITERATIONS = 200_000

_SALT_BYTES = 16
_DERIVED_BYTES = 32
_LEGACY_FORGE_ITERATIONS = 200_000
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_HEX_RE = re.compile(r"^[0-9a-fA-F]+$")


def hash_password(password: str, *, iterations: int = DEFAULT_ITERATIONS) -> str:
    """Hash ``password`` in the canonical pbkdf2 format."""
    if iterations < 1:
        raise ValueError("iterations must be positive")
    salt = secrets.token_bytes(_SALT_BYTES)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, iterations, dklen=_DERIVED_BYTES
    )
    return "pbkdf2${}${}${}".format(
        iterations,
        base64.b64encode(salt).decode("ascii"),
        base64.b64encode(digest).decode("ascii"),
    )


def verify_password(password: str, stored: str | None) -> bool:
    """Verify ``password`` against any supported stored format, in constant time."""
    if not stored or password is None:
        return False
    parts = stored.split("$")
    try:
        if len(parts) == 4 and parts[0] == "pbkdf2":
            iterations = int(parts[1])
            salt = base64.b64decode(parts[2], validate=True)
            expected = base64.b64decode(parts[3], validate=True)
            # Bound work/memory from stored values: canonical hashes use a
            # 32-byte digest and a 16-byte salt; anything wildly off-spec is
            # treated as malformed rather than honored.
            if not (1 <= iterations <= 10_000_000):
                return False
            if not (8 <= len(salt) <= 64) or len(expected) != _DERIVED_BYTES:
                return False
            candidate = hashlib.pbkdf2_hmac(
                "sha256",
                password.encode("utf-8"),
                salt,
                iterations,
                dklen=_DERIVED_BYTES,
            )
            return hmac.compare_digest(candidate, expected)
        if len(parts) == 3 and parts[0] == "pbkdf2":
            # Forge legacy: hex salt participates as its stored string bytes.
            salt_text, expected_hex = parts[1], parts[2]
            if not _HEX_RE.fullmatch(salt_text) or not _SHA256_HEX_RE.fullmatch(
                expected_hex
            ):
                return False
            candidate = hashlib.pbkdf2_hmac(
                "sha256",
                password.encode("utf-8"),
                salt_text.encode("ascii"),
                _LEGACY_FORGE_ITERATIONS,
                dklen=_DERIVED_BYTES,
            )
            return hmac.compare_digest(candidate.hex(), expected_hex)
        if _SHA256_HEX_RE.fullmatch(stored):
            legacy = hashlib.sha256(password.encode("utf-8")).hexdigest()
            return hmac.compare_digest(legacy, stored)
    except (ValueError, TypeError, OverflowError, UnicodeError):
        return False
    return False


__all__ = ["DEFAULT_ITERATIONS", "hash_password", "verify_password"]
