"""Deterministic provider resilience and retry-safe execution contracts."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import Enum
from threading import RLock
from time import monotonic
from typing import Generic, TypeVar

T = TypeVar("T")


class CircuitState(str, Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


@dataclass
class ProviderHealth:
    name: str
    failure_threshold: int = 3
    recovery_seconds: float = 30.0
    successes: int = 0
    failures: int = 0
    consecutive_failures: int = 0
    latency_ms_ema: float | None = None
    opened_at: float | None = None
    _lock: RLock = field(default_factory=RLock, init=False, repr=False)

    @property
    def state(self) -> CircuitState:
        with self._lock:
            if self.opened_at is None:
                return CircuitState.CLOSED
            if monotonic() - self.opened_at >= self.recovery_seconds:
                return CircuitState.HALF_OPEN
            return CircuitState.OPEN

    @property
    def score(self) -> float:
        with self._lock:
            reliability = (self.successes + 1) / (self.successes + self.failures + 2)
            latency_penalty = min((self.latency_ms_ema or 0.0) / 60_000.0, 0.5)
            circuit_penalty = 1.0 if self.state is CircuitState.OPEN else 0.0
            return max(0.0, reliability - latency_penalty - circuit_penalty)

    def record_success(self, latency_ms: float) -> None:
        with self._lock:
            self.successes += 1
            self.consecutive_failures = 0
            self.opened_at = None
            alpha = 0.2
            self.latency_ms_ema = (
                latency_ms
                if self.latency_ms_ema is None
                else alpha * latency_ms + (1 - alpha) * self.latency_ms_ema
            )

    def record_failure(self) -> None:
        with self._lock:
            self.failures += 1
            self.consecutive_failures += 1
            if self.consecutive_failures >= self.failure_threshold:
                self.opened_at = monotonic()


@dataclass
class ProviderPool(Generic[T]):
    providers: list[T]
    name: Callable[[T], str]
    health: dict[str, ProviderHealth] = field(default_factory=dict)
    _lock: RLock = field(default_factory=RLock, init=False, repr=False)

    def ordered(self) -> list[T]:
        with self._lock:
            available = [
                provider
                for provider in self.providers
                if self.health.setdefault(
                    self.name(provider), ProviderHealth(self.name(provider))
                ).state
                is not CircuitState.OPEN
            ]
            return sorted(
                available,
                key=lambda item: self.health[self.name(item)].score,
                reverse=True,
            )

    def call(self, invoke: Callable[[T], T]) -> T:
        # Process-control exceptions are never provider failures: converting
        # KeyboardInterrupt/SystemExit into "all providers failed" masked real
        # shutdown (0.18.1).
        errors: list[BaseException] = []
        for provider in self.ordered():
            started = monotonic()
            with self._lock:
                health = self.health[self.name(provider)]
            try:
                result = invoke(provider)
            except Exception as exc:  # noqa: BLE001 - per-provider isolation: record failure, try next provider
                with self._lock:
                    health.record_failure()
                errors.append(exc)
                continue
            with self._lock:
                health.record_success((monotonic() - started) * 1000)
            return result
        if errors:
            raise RuntimeError("all configured providers failed") from errors[-1]
        raise RuntimeError("no healthy provider is available")


class CircuitOpenError(RuntimeError):
    """Raised when a call is rejected because the circuit is open."""


@dataclass
class CircuitBreaker:
    """Single-producer circuit breaker with a single half-open trial.

    ``allow()`` admits calls while closed. After ``failure_threshold``
    consecutive failures the circuit opens for ``recovery_seconds``; then
    exactly one trial call is admitted (concurrent callers are rejected with
    :class:`CircuitOpenError`). A trial that exits without reporting an
    outcome can be released with :meth:`abandon_trial`, or automatically
    re-admitted after ``trial_timeout`` seconds, so an abandoned trial never
    wedges the circuit. Thread-safe.
    """

    failure_threshold: int = 3
    recovery_seconds: float = 30.0
    trial_timeout: float | None = None
    _failures: int = field(default=0, init=False, repr=False)
    _opened_at: float | None = field(default=None, init=False, repr=False)
    _trial_started_at: float | None = field(default=None, init=False, repr=False)
    _trial_in_progress: bool = field(default=False, init=False, repr=False)
    _lock: RLock = field(default_factory=RLock, init=False, repr=False)

    def __post_init__(self) -> None:
        if isinstance(self.failure_threshold, bool) or self.failure_threshold < 1:
            raise ValueError("failure_threshold must be a positive integer")
        if self.recovery_seconds < 0:
            raise ValueError("recovery_seconds must be >= 0")
        if self.trial_timeout is not None and self.trial_timeout <= 0:
            raise ValueError("trial_timeout must be positive when set")

    @property
    def state(self) -> CircuitState:
        with self._lock:
            if self._opened_at is None:
                return CircuitState.CLOSED
            if monotonic() - self._opened_at >= self.recovery_seconds:
                return CircuitState.HALF_OPEN
            return CircuitState.OPEN

    @property
    def failures(self) -> int:
        with self._lock:
            return self._failures

    def allow(self) -> None:
        """Admit one call or raise :class:`CircuitOpenError`."""
        with self._lock:
            if self._opened_at is None:
                return
            now = monotonic()
            if now - self._opened_at < self.recovery_seconds:
                raise CircuitOpenError("circuit is open")
            if self._trial_in_progress:
                trial_expired = (
                    self.trial_timeout is not None
                    and self._trial_started_at is not None
                    and now - self._trial_started_at > self.trial_timeout
                )
                if not trial_expired:
                    raise CircuitOpenError(
                        "circuit is open (half-open trial in progress)"
                    )
            self._trial_in_progress = True
            self._trial_started_at = now

    def abandon_trial(self) -> None:
        """Release a half-open trial whose outcome was never reported."""
        with self._lock:
            self._trial_in_progress = False
            self._trial_started_at = None

    def success(self) -> None:
        with self._lock:
            self._failures = 0
            self._opened_at = None
            self._trial_in_progress = False
            self._trial_started_at = None

    def failure(self) -> None:
        with self._lock:
            if self._trial_in_progress or self._opened_at is not None:
                self._opened_at = monotonic()
                self._trial_in_progress = False
                self._trial_started_at = None
                return
            self._failures += 1
            if self._failures >= self.failure_threshold:
                self._opened_at = monotonic()


@dataclass
class IdempotencyLedger:
    """Caches completed tool results so retries never repeat side effects.

    The ledger is thread-safe (0.18.1): the completed/in-flight check-then-add
    is now performed under a re-entrant lock, so two threads racing on the
    same key execute the side effect exactly once.
    """

    completed: dict[str, object] = field(default_factory=dict)
    in_flight: set[str] = field(default_factory=set)
    _lock: RLock = field(default_factory=RLock, init=False, repr=False)

    def execute(self, key: str, operation: Callable[[], T]) -> T:
        with self._lock:
            if key in self.completed:
                return self.completed[key]  # type: ignore[return-value]
            if key in self.in_flight:
                raise RuntimeError(f"operation is already in flight: {key}")
            self.in_flight.add(key)
            try:
                result = operation()
                self.completed[key] = result
                return result
            finally:
                self.in_flight.discard(key)


def _validate_retry_bounds(
    max_attempts: int, base_delay_seconds: float, max_delay_seconds: float
) -> None:
    if max_attempts < 1:
        raise ValueError("max_attempts must be >= 1")
    if base_delay_seconds < 0 or max_delay_seconds < 0:
        raise ValueError("retry delays must be >= 0")


def retry_call(
    operation: Callable[[], T],
    *,
    max_attempts: int = 3,
    base_delay_seconds: float = 0.25,
    max_delay_seconds: float = 4.0,
    retry_if: Callable[[BaseException], bool] | None = None,
    on_retry: Callable[[BaseException, int], None] | None = None,
    sleep: Callable[[float], None] | None = None,
) -> T:
    """Run ``operation`` with bounded exponential-backoff retries.

    ``retry_if`` decides whether a failure is retryable (default: every
    ``Exception``; process-control exceptions are never caught). ``on_retry``
    is invoked with ``(exception, attempt)`` before each backoff sleep, which
    is where callers attach logging/metrics. ``sleep`` is injectable for
    tests; when omitted, ``time.sleep`` is resolved at call time (so
    patching ``time.sleep`` intercepts backoff). The last exception is
    re-raised when attempts are exhausted or a failure is not retryable.
    """
    _validate_retry_bounds(max_attempts, base_delay_seconds, max_delay_seconds)
    sleep_fn = sleep if sleep is not None else time.sleep
    last_error: BaseException | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            return operation()
        except Exception as exc:
            last_error = exc
            if attempt >= max_attempts or (retry_if is not None and not retry_if(exc)):
                raise
            if on_retry is not None:
                on_retry(exc, attempt)
            sleep_fn(min(max_delay_seconds, base_delay_seconds * (2 ** (attempt - 1))))
    assert last_error is not None  # pragma: no cover - loop always returns/raises
    raise last_error


async def retry_async(
    operation: Callable[[], Awaitable[T]],
    *,
    max_attempts: int = 3,
    base_delay_seconds: float = 0.25,
    max_delay_seconds: float = 4.0,
    retry_if: Callable[[BaseException], bool] | None = None,
    on_retry: Callable[[BaseException, int], None] | None = None,
    sleep: Callable[[float], Awaitable[None]] | None = None,
) -> T:
    """Async twin of :func:`retry_call` (``asyncio.sleep`` by default)."""
    _validate_retry_bounds(max_attempts, base_delay_seconds, max_delay_seconds)
    sleep_fn = sleep if sleep is not None else asyncio.sleep
    last_error: BaseException | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            return await operation()
        except Exception as exc:
            last_error = exc
            if attempt >= max_attempts or (retry_if is not None and not retry_if(exc)):
                raise
            if on_retry is not None:
                on_retry(exc, attempt)
            await sleep_fn(
                min(max_delay_seconds, base_delay_seconds * (2 ** (attempt - 1)))
            )
    assert last_error is not None  # pragma: no cover - loop always returns/raises
    raise last_error
