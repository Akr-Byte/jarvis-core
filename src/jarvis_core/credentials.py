"""Fernet credential encryption wrapper (lazy ``cryptography`` import).

``cryptography`` is the one third-party dependency this module needs, and
only when it is actually used: importing ``jarvis_core`` stays
dependency-free, constructing a cipher without the package installed
raises a clear ``RuntimeError``. Key handling follows the conventions the
services already converged on: raw ``Fernet.generate_key()`` keys
(AI Stack BYOK, Forge credentials), fail-closed decrypt, and an
``enc::`` prefix format (Newsroom) for values that may sit next to legacy
plaintext in the same column. Passphrase derivation is Newsroom's legacy
scheme, kept here for migration compatibility.
"""

from __future__ import annotations

import base64
import hashlib
from typing import Any

DEFAULT_PREFIX = "enc::"


def _fernet_class() -> Any:
    try:
        from cryptography.fernet import Fernet
    except ImportError as exc:  # pragma: no cover - exercised via monkeypatch
        raise RuntimeError(
            "jarvis_core.credentials requires the 'cryptography' package"
        ) from exc
    return Fernet


def derive_key_from_passphrase(passphrase: str) -> bytes:
    """Derive a Fernet key from a passphrase (Newsroom legacy derivation)."""
    raw = hashlib.sha256(passphrase.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(raw)


class FernetCipher:
    """Encrypt/decrypt secrets with a single Fernet key."""

    def __init__(self, key: str | bytes) -> None:
        fernet_cls = _fernet_class()
        raw = key.encode("utf-8") if isinstance(key, str) else key
        try:
            self._fernet = fernet_cls(raw)
        except (ValueError, TypeError) as exc:
            raise ValueError("invalid Fernet key") from exc

    @staticmethod
    def generate_key() -> str:
        """Generate a fresh Fernet key (urlsafe-base64 string)."""
        return _fernet_class().generate_key().decode("ascii")

    @staticmethod
    def is_valid_key(key: str | bytes) -> bool:
        try:
            FernetCipher(key)
        except (ValueError, TypeError, AttributeError, ImportError):
            return False
        return True

    def encrypt(self, plaintext: str) -> str:
        """Encrypt ``plaintext`` and return the Fernet token string."""
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")

    def decrypt(self, token: str) -> str:
        """Decrypt a Fernet token. Raises ``ValueError`` on any failure."""
        from cryptography.fernet import InvalidToken

        try:
            return self._fernet.decrypt(token.encode("ascii")).decode("utf-8")
        except InvalidToken as exc:
            raise ValueError("invalid encrypted secret") from exc

    def encrypt_prefixed(self, plaintext: str, *, prefix: str = DEFAULT_PREFIX) -> str:
        """Encrypt and prefix (``enc::<token>`` storage format)."""
        if not plaintext:
            return plaintext
        return prefix + self.encrypt(plaintext)

    def decrypt_prefixed(
        self,
        token: str,
        *,
        prefix: str = DEFAULT_PREFIX,
        allow_legacy_plaintext: bool = False,
    ) -> str:
        """Decrypt a prefixed token.

        Prefixed values must decrypt or ``ValueError`` is raised (fail
        closed). Non-prefixed values are legacy plaintext: returned
        unchanged only when ``allow_legacy_plaintext`` is set (Newsroom's
        pre-encryption rows), otherwise ``ValueError``.
        """
        if token.startswith(prefix):
            return self.decrypt(token[len(prefix) :])
        if allow_legacy_plaintext:
            return token
        raise ValueError("secret is not in prefixed encrypted format")


__all__ = ["DEFAULT_PREFIX", "FernetCipher", "derive_key_from_passphrase"]
