"""In-memory sliding-window rate limiting (algorithm only, no persistence).

Services that need durable or cross-process limits keep their own stores and
can mirror this decision shape; single-process callers use the limiter here.
Rejected hits are never recorded, so ``retry_after_seconds`` always points at
the earliest in-window expiry that would free a slot.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from math import ceil, isfinite
from threading import RLock
from time import monotonic


@dataclass(frozen=True)
class RateLimitDecision:
    allowed: bool
    retry_after_seconds: float
    remaining: int
    limit: int


class SlidingWindowRateLimiter:
    """Thread-safe per-key sliding-window limiter over monotonic timestamps."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = {}
        self._lock = RLock()

    def check_and_hit(
        self,
        key: str,
        *,
        limit: int,
        window_seconds: float,
        now: float | None = None,
    ) -> RateLimitDecision:
        """Record one hit for ``key`` when within ``limit`` per window."""
        if limit <= 0 or window_seconds <= 0 or not isfinite(window_seconds):
            raise ValueError("limit and window_seconds must be positive and finite")
        timestamp = monotonic() if now is None else now
        cutoff = timestamp - window_seconds
        with self._lock:
            bucket = self._hits.setdefault(key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                retry_after = max(0.0, bucket[0] + window_seconds - timestamp)
                return RateLimitDecision(
                    allowed=False,
                    retry_after_seconds=float(ceil(retry_after)),
                    remaining=0,
                    limit=limit,
                )
            bucket.append(timestamp)
            return RateLimitDecision(
                allowed=True,
                retry_after_seconds=0.0,
                remaining=limit - len(bucket),
                limit=limit,
            )

    def peek(
        self,
        key: str,
        *,
        limit: int,
        window_seconds: float,
        now: float | None = None,
    ) -> RateLimitDecision:
        """Return the current decision for ``key`` without recording a hit."""
        if limit <= 0 or window_seconds <= 0 or not isfinite(window_seconds):
            raise ValueError("limit and window_seconds must be positive and finite")
        timestamp = monotonic() if now is None else now
        cutoff = timestamp - window_seconds
        with self._lock:
            bucket = self._hits.get(key)
            if not bucket:
                return RateLimitDecision(True, 0.0, limit, limit)
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                retry_after = max(0.0, bucket[0] + window_seconds - timestamp)
                return RateLimitDecision(False, float(ceil(retry_after)), 0, limit)
            return RateLimitDecision(True, 0.0, limit - len(bucket), limit)

    def reset(self, key: str | None = None) -> None:
        """Drop recorded hits for one key, or for every key when omitted."""
        with self._lock:
            if key is None:
                self._hits.clear()
            else:
                self._hits.pop(key, None)


__all__ = ["RateLimitDecision", "SlidingWindowRateLimiter"]
