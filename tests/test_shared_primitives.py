"""Tests for the shared primitives promoted in 0.21.0."""

import pytest

from jarvis_core import (
    CircuitBreaker,
    CircuitOpenError,
    CircuitState,
    RateLimitDecision,
    SSEFrame,
    SlidingWindowRateLimiter,
    configure_otel,
    iter_sse_frames,
    safe_traceparent,
    scrub_secret_env,
    traceparent_for,
)
from jarvis_core import telemetry as telemetry_module

VALID = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"


# --- http_headers: traceparent -------------------------------------------------


def test_safe_traceparent_accepts_and_canonicalizes():
    assert safe_traceparent(VALID) == VALID
    assert safe_traceparent(VALID.upper().replace("00-", "00-", 1)) is not None
    assert safe_traceparent("0A-" + VALID[3:].upper()) == "0a-" + VALID[3:]


def test_safe_traceparent_rejects_malformed_values():
    assert safe_traceparent(None) is None
    assert safe_traceparent("") is None
    assert safe_traceparent("00-xyz") is None
    assert safe_traceparent(VALID + "0") is None
    # Reserved version "ff" is invalid per the W3C spec.
    assert safe_traceparent("ff-" + VALID[3:]) is None
    # Zero trace/span ids are invalid.
    assert safe_traceparent("00-" + "0" * 32 + VALID[36:]) is None
    assert safe_traceparent(VALID[:36] + "0" * 16 + "-01") is None


def test_traceparent_for_seed_is_stable_with_fresh_span():
    first = traceparent_for("session-1")
    second = traceparent_for("session-1")
    assert first is not None and second is not None
    assert safe_traceparent(first) == first
    # Same seed -> same trace id; span id rotates per request.
    assert first.split("-")[1] == second.split("-")[1]
    assert first.split("-")[2] != second.split("-")[2]


def test_traceparent_for_explicit_wins_and_absence_is_none():
    assert traceparent_for("seed", explicit=VALID) == VALID
    assert traceparent_for("seed", explicit="garbage") is not None
    assert traceparent_for(None) is None
    assert traceparent_for("") is None
    assert traceparent_for(None, explicit=VALID) == VALID


# --- resilience: CircuitBreaker ------------------------------------------------


class FakeClock:
    def __init__(self) -> None:
        self.now = 1_000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock(monkeypatch):
    fake = FakeClock()
    monkeypatch.setattr("jarvis_core.resilience.monotonic", fake)
    return fake


def test_circuit_breaker_opens_after_threshold(clock):
    breaker = CircuitBreaker(failure_threshold=2, recovery_seconds=30.0)
    breaker.allow()
    breaker.failure()
    assert breaker.state is CircuitState.CLOSED
    breaker.allow()
    breaker.failure()
    assert breaker.state is CircuitState.OPEN
    with pytest.raises(CircuitOpenError):
        breaker.allow()


def test_circuit_breaker_half_open_single_trial(clock):
    breaker = CircuitBreaker(failure_threshold=1, recovery_seconds=10.0)
    breaker.failure()
    clock.advance(10.0)
    assert breaker.state is CircuitState.HALF_OPEN
    breaker.allow()  # the one trial
    with pytest.raises(CircuitOpenError):
        breaker.allow()
    breaker.success()
    assert breaker.state is CircuitState.CLOSED
    breaker.allow()


def test_circuit_breaker_failed_trial_reopens(clock):
    breaker = CircuitBreaker(failure_threshold=1, recovery_seconds=10.0)
    breaker.failure()
    clock.advance(11.0)
    breaker.allow()
    breaker.failure()
    assert breaker.state is CircuitState.OPEN
    with pytest.raises(CircuitOpenError):
        breaker.allow()


def test_circuit_breaker_abandon_and_trial_timeout(clock):
    breaker = CircuitBreaker(
        failure_threshold=1, recovery_seconds=10.0, trial_timeout=5.0
    )
    breaker.failure()
    clock.advance(10.0)
    breaker.allow()
    breaker.abandon_trial()
    breaker.allow()  # fresh trial after abandonment
    with pytest.raises(CircuitOpenError):
        breaker.allow()
    clock.advance(6.0)  # trial_timeout elapsed: a fresh trial may start
    breaker.allow()


def test_circuit_breaker_success_resets_failures(clock):
    breaker = CircuitBreaker(failure_threshold=3, recovery_seconds=10.0)
    breaker.failure()
    breaker.failure()
    breaker.success()
    assert breaker.failures == 0
    breaker.failure()
    assert breaker.state is CircuitState.CLOSED


# --- rate_limit ----------------------------------------------------------------


def test_rate_limiter_allows_up_to_limit_then_rejects():
    limiter = SlidingWindowRateLimiter()
    first = limiter.check_and_hit("k", limit=2, window_seconds=60.0, now=100.0)
    assert first == RateLimitDecision(True, 0.0, 1, 2)
    second = limiter.check_and_hit("k", limit=2, window_seconds=60.0, now=101.0)
    assert second.allowed and second.remaining == 0
    rejected = limiter.check_and_hit("k", limit=2, window_seconds=60.0, now=102.0)
    assert not rejected.allowed
    assert rejected.retry_after_seconds == 58.0  # oldest hit (100) + 60 - 102
    assert rejected.remaining == 0


def test_rate_limiter_rejected_hits_are_not_recorded():
    limiter = SlidingWindowRateLimiter()
    limiter.check_and_hit("k", limit=1, window_seconds=10.0, now=0.0)
    assert not limiter.check_and_hit("k", limit=1, window_seconds=10.0, now=1.0).allowed
    # At t=10 the original hit expires; the rejected hit at t=1 must not count.
    assert limiter.check_and_hit("k", limit=1, window_seconds=10.0, now=10.0).allowed


def test_rate_limiter_peek_does_not_record_and_keys_are_independent():
    limiter = SlidingWindowRateLimiter()
    assert limiter.peek("a", limit=1, window_seconds=10.0, now=0.0).allowed
    assert limiter.check_and_hit("a", limit=1, window_seconds=10.0, now=0.0).allowed
    assert not limiter.peek("a", limit=1, window_seconds=10.0, now=1.0).allowed
    assert limiter.check_and_hit("b", limit=1, window_seconds=10.0, now=1.0).allowed


def test_rate_limiter_reset_and_validation():
    limiter = SlidingWindowRateLimiter()
    limiter.check_and_hit("k", limit=1, window_seconds=10.0, now=0.0)
    limiter.reset("k")
    assert limiter.check_and_hit("k", limit=1, window_seconds=10.0, now=0.0).allowed
    limiter.reset()
    assert limiter.peek("k", limit=1, window_seconds=10.0, now=0.0).remaining == 1
    with pytest.raises(ValueError):
        limiter.check_and_hit("k", limit=0, window_seconds=10.0, now=0.0)
    with pytest.raises(ValueError):
        limiter.check_and_hit("k", limit=1, window_seconds=0.0, now=0.0)


# --- sse ------------------------------------------------------------------------


def test_sse_parses_data_id_event_and_multiline():
    lines = [
        "id: 7",
        "event: update",
        "data: first",
        "data: second",
        "",
        "data: [DONE]",
        "",
    ]
    frames = list(iter_sse_frames(lines))
    assert frames == [
        SSEFrame(data="first\nsecond", event="update", id="7"),
        SSEFrame(data="[DONE]"),
    ]


def test_sse_comments_crlf_and_eof_flush():
    lines = [": keep-alive\r\n", "data: payload\r\n"]
    frames = list(iter_sse_frames(lines))
    assert len(frames) == 1
    assert frames[0].data == "payload"
    assert frames[0].comment == "keep-alive"


def test_sse_ignores_unknown_fields_and_blank_starts():
    frames = list(iter_sse_frames(["", "retry: 100", "data:x", "", ""]))
    assert frames == [SSEFrame(data="x")]


def test_sse_strips_single_leading_space_only():
    frames = list(iter_sse_frames(["data:  indented", ""]))
    assert frames[0].data == " indented"


# --- env: scrub_secret_env -------------------------------------------------------


def test_scrub_secret_env_drops_credentials_keeps_plain_vars():
    environ = {
        "PLAIN": "1",
        "MY_API_KEY": "sk-test",
        "AWS_SECRET_ACCESS_KEY": "x",
        "DATABASE_URL": "postgresql://user:pass@host/db",
        "PUBLIC_URL": "https://example.com/path",
        "lowercase_token": "t",
    }
    scrubbed = scrub_secret_env(environ)
    assert scrubbed == {"PLAIN": "1", "PUBLIC_URL": "https://example.com/path"}
    assert "MY_API_KEY" in environ  # input untouched


def test_scrub_secret_env_extra_markers():
    environ = {
        "MY_PASSWD_FILE": "x",
        "custom_signing_value": "y",
        "PLAIN_VAR": "keep",
    }
    scrubbed = scrub_secret_env(environ, extra_markers=("passwd", "signing"))
    assert "MY_PASSWD_FILE" not in scrubbed
    assert "custom_signing_value" not in scrubbed
    assert scrubbed["PLAIN_VAR"] == "keep"
    # allowlist still wins over extra markers
    kept = scrub_secret_env(
        environ, allow={"MY_PASSWD_FILE"}, extra_markers=("passwd",)
    )
    assert kept["MY_PASSWD_FILE"] == "x"
    # empty markers are ignored, not matched everywhere
    assert scrub_secret_env(environ, extra_markers=("",))["PLAIN_VAR"] == "keep"


def test_scrub_secret_env_allow_override_and_url_credentials():
    environ = {
        "SERVICE_URL_WITH_CREDS": "https://user:pass@example.com",
        "MY_API_KEY": "sk-test",
    }
    scrubbed = scrub_secret_env(environ, allow={"MY_API_KEY"})
    assert scrubbed == {"MY_API_KEY": "sk-test"}


# --- telemetry: configure_otel ---------------------------------------------------


def test_configure_otel_without_endpoint_is_noop(monkeypatch):
    monkeypatch.setattr(telemetry_module, "_OTEL_CONFIGURED", None)
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    assert configure_otel("svc") is False
    # No endpoint: state stays undecided so a later call may still configure.
    assert configure_otel("svc") is False


def test_configure_otel_unavailable_packages_cache_failure(monkeypatch):
    import sys

    monkeypatch.setattr(telemetry_module, "_OTEL_CONFIGURED", None)
    monkeypatch.setitem(sys.modules, "opentelemetry", None)
    assert configure_otel("svc", endpoint="http://localhost:4318") is False
    # Attempt happens at most once; failure is remembered.
    assert configure_otel("svc", endpoint="http://localhost:4318") is False


# --- hardening: validation, concurrency, adversarial inputs ----------------------


def test_circuit_breaker_rejects_invalid_configuration():
    with pytest.raises(ValueError):
        CircuitBreaker(failure_threshold=0)
    with pytest.raises(ValueError):
        CircuitBreaker(failure_threshold=True)
    with pytest.raises(ValueError):
        CircuitBreaker(recovery_seconds=-1.0)
    with pytest.raises(ValueError):
        CircuitBreaker(trial_timeout=0.0)


def test_circuit_breaker_concurrent_half_open_admits_one_trial(clock):
    breaker = CircuitBreaker(failure_threshold=1, recovery_seconds=1.0)
    breaker.failure()
    clock.advance(2.0)

    from concurrent.futures import ThreadPoolExecutor

    def attempt() -> bool:
        try:
            breaker.allow()
            return True
        except CircuitOpenError:
            return False

    with ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(lambda _: attempt(), range(64)))
    assert sum(results) == 1


def test_circuit_breaker_abandon_when_closed_is_noop(clock):
    breaker = CircuitBreaker(failure_threshold=1, recovery_seconds=1.0)
    breaker.abandon_trial()
    assert breaker.state is CircuitState.CLOSED
    breaker.allow()


def test_rate_limiter_concurrent_hits_respect_limit_exactly():
    from concurrent.futures import ThreadPoolExecutor

    limiter = SlidingWindowRateLimiter()

    def hit(_: int) -> bool:
        return limiter.check_and_hit(
            "k", limit=50, window_seconds=60.0, now=1000.0
        ).allowed

    with ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(hit, range(200)))
    assert sum(results) == 50


def test_rate_limiter_rejects_non_finite_window():
    limiter = SlidingWindowRateLimiter()
    with pytest.raises(ValueError):
        limiter.check_and_hit("k", limit=1, window_seconds=float("inf"), now=0.0)
    with pytest.raises(ValueError):
        limiter.peek("k", limit=1, window_seconds=float("nan"), now=0.0)


def test_rate_limiter_boundary_hit_expires_exactly_at_window():
    limiter = SlidingWindowRateLimiter()
    limiter.check_and_hit("k", limit=1, window_seconds=10.0, now=5.0)
    assert not limiter.peek("k", limit=1, window_seconds=10.0, now=14.9).allowed
    assert limiter.peek("k", limit=1, window_seconds=10.0, now=15.0).allowed


def test_sse_bytes_lines_and_frame_independence():
    frames = list(iter_sse_frames([b"data: one\n", b"\n", b"data: two\n", b"\n"]))
    assert [f.data for f in frames] == ["one", "two"]
    # Mutating a later frame must not affect an earlier yielded frame.
    frames[1].data = "mutated"
    assert frames[0].data == "one"


def test_sse_id_with_nul_ignored_and_bare_data_field():
    frames = list(iter_sse_frames(["id: bad\x00id", "data", "data: x", ""]))
    assert frames[0].id is None
    assert frames[0].data == "\nx"


def test_sse_never_crashes_on_garbage_lines():
    garbage = ["\x00\x01", ":", "::", "data", "no-colon-here", "event", "id:", ":x"]
    frames = list(iter_sse_frames(garbage))
    assert all(isinstance(f, SSEFrame) for f in frames)


def test_safe_traceparent_fuzz_roundtrip():
    import random

    rng = random.Random(20261207)
    alphabet = "0123456789abcdef-xyzABCDEF\n"
    for _ in range(500):
        candidate = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 60)))
        result = safe_traceparent(candidate)
        if result is not None:
            assert len(result) == 55
            assert safe_traceparent(result) == result


def test_scrub_secret_env_invalid_url_and_default_environ(monkeypatch):
    environ = {"BROKEN_URL": "http://[::1", "OK": "1"}
    scrubbed = scrub_secret_env(environ)
    assert scrubbed["OK"] == "1"  # malformed URL value must not crash

    monkeypatch.setenv("DEFAULTED_SECRET_KEY", "shh")
    monkeypatch.setenv("DEFAULTED_PLAIN", "visible")
    scrubbed_default = scrub_secret_env()
    assert "DEFAULTED_SECRET_KEY" not in scrubbed_default
    assert scrubbed_default["DEFAULTED_PLAIN"] == "visible"
    assert "DEFAULTED_SECRET_KEY" in __import__("os").environ


# --- keys: webhook HMAC helpers ---------------------------------------------------


def test_hmac_sign_and_verify_roundtrip():
    from jarvis_core import hmac_sha256_hex, sign_hmac_sha256, verify_hmac_sha256

    assert verify_hmac_sha256("secret", b"body", sign_hmac_sha256("secret", b"body"))
    expected = hmac_sha256_hex("secret", b"body")
    assert sign_hmac_sha256("secret", b"body") == f"sha256={expected}"
    assert hmac_sha256_hex(b"secret", "body") == expected
    # Hex case and surrounding whitespace are tolerated.
    assert verify_hmac_sha256("secret", b"body", f"sha256={expected.upper()} ")
    # Bare hex verifies when no prefix is required.
    assert verify_hmac_sha256("secret", b"body", expected, prefix="")


def test_verify_hmac_sha256_fails_closed():
    from jarvis_core import verify_hmac_sha256

    assert not verify_hmac_sha256("", b"body", "sha256=abc")
    assert not verify_hmac_sha256("secret", b"body", None)
    assert not verify_hmac_sha256("secret", b"body", "")
    assert not verify_hmac_sha256("secret", b"body", "md5=abc")
    assert not verify_hmac_sha256("secret", b"tampered", "sha256=" + "0" * 64)
    assert not verify_hmac_sha256("secret", b"body", "sha256=not-hex")
