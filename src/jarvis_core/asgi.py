"""Pure-ASGI middleware shared by Jarvis services (no framework imports).

Both middlewares operate at the ASGI level so they compose with FastAPI,
Starlette, or a bare ASGI app unchanged:

- ``CorrelationMiddleware`` echoes a *validated* ``x-correlation-id`` /
  ``x-request-id`` (via ``safe_request_id``) or generates a fresh uuid4 hex
  id, and stamps it on the response. Caller-controlled values are never
  reflected verbatim.
- ``SecurityHeadersMiddleware`` appends defense-in-depth response headers
  (``X-Content-Type-Options: nosniff``, ``X-Frame-Options: DENY``,
  ``Referrer-Policy: no-referrer``) without overriding explicit values.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from typing import Any, ClassVar

from .http_headers import safe_request_id

ASGIApp = Callable[..., Awaitable[Any]]

_REQUEST_ID_HEADERS = (b"x-request-id", b"x-correlation-id")


def _header_value(headers: list[tuple[bytes, bytes]], name: bytes) -> str | None:
    for key, value in headers:
        if key.lower() == name:
            return value.decode("latin-1", errors="replace")
    return None


def _with_headers(
    headers: list[tuple[bytes, bytes]], additions: dict[bytes, bytes]
) -> list[tuple[bytes, bytes]]:
    present = {key.lower() for key, _ in headers}
    merged = list(headers)
    for name, value in additions.items():
        if name.lower() not in present:
            merged.append((name, value))
    return merged


class CorrelationMiddleware:
    """Stamp a safe correlation/request id on every HTTP response."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        request_headers = scope.get("headers") or []
        correlation_id = (
            safe_request_id(_header_value(request_headers, b"x-correlation-id"))
            or safe_request_id(_header_value(request_headers, b"x-request-id"))
            or uuid.uuid4().hex
        )

        async def send_with_ids(message) -> None:
            if message.get("type") == "http.response.start":
                message = {
                    **message,
                    "headers": _with_headers(
                        list(message.get("headers") or []),
                        {
                            b"x-correlation-id": correlation_id.encode("latin-1"),
                            b"x-request-id": correlation_id.encode("latin-1"),
                        },
                    ),
                }
            await send(message)

        await self.app(scope, receive, send_with_ids)


class SecurityHeadersMiddleware:
    """Append defense-in-depth headers to every HTTP response."""

    _HEADERS: ClassVar[dict[bytes, bytes]] = {
        b"x-content-type-options": b"nosniff",
        b"x-frame-options": b"DENY",
        b"referrer-policy": b"no-referrer",
    }

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message) -> None:
            if message.get("type") == "http.response.start":
                message = {
                    **message,
                    "headers": _with_headers(
                        list(message.get("headers") or []), dict(self._HEADERS)
                    ),
                }
            await send(message)

        await self.app(scope, receive, send_with_headers)


__all__ = ["ASGIApp", "CorrelationMiddleware", "SecurityHeadersMiddleware"]
