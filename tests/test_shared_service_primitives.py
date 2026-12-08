"""Tests for the shared service primitives promoted in 0.22.0."""

import asyncio
import base64
import hashlib
import logging
import socket
import time

import pytest

from jarvis_core import (
    CorrelationMiddleware,
    RedactingFilter,
    SecurityHeadersMiddleware,
    chunk_text,
    format_sse_comment,
    format_sse_frame,
    hash_password,
    is_public_url,
    iter_sse_frames,
    normalize_usage,
    parse_searxng_results,
    redact_log_event,
    retry_async,
    retry_call,
    validate_public_url,
    verify_password,
)
from jarvis_core import url_safety


# --- passwords -------------------------------------------------------------------


def test_password_roundtrip_and_wrong_password():
    stored = hash_password("correct horse battery staple")
    assert stored.startswith("pbkdf2$200000$")
    assert verify_password("correct horse battery staple", stored)
    assert not verify_password("wrong", stored)
    assert not verify_password("", stored)


def test_password_legacy_forge_format_verifies():
    salt = "ab" * 16  # token_hex(16) shape: 32 hex chars, used as string bytes
    dk = hashlib.pbkdf2_hmac("sha256", b"hunter2", salt.encode(), 200_000, dklen=32)
    stored = f"pbkdf2${salt}${dk.hex()}"
    assert verify_password("hunter2", stored)
    assert not verify_password("hunter3", stored)


def test_password_legacy_bare_sha256_verifies():
    stored = hashlib.sha256(b"hunter2").hexdigest()
    assert verify_password("hunter2", stored)
    assert not verify_password("hunter3", stored)


def test_password_malformed_stored_values_fail_closed():
    assert not verify_password("x", None)
    assert not verify_password("x", "")
    assert not verify_password("x", "garbage")
    assert not verify_password("x", "pbkdf2$notanint$AA==$AA==")
    assert not verify_password("x", "pbkdf2$200000$not-base64!!$AA==")
    # Absurd iteration counts are rejected before any PBKDF2 work.
    huge = "pbkdf2$11000000${}${}".format(
        base64.b64encode(b"0" * 16).decode(), base64.b64encode(b"0" * 32).decode()
    )
    assert not verify_password("x", huge)
    # Wrong digest length is malformed, not honored.
    short = "pbkdf2$1000${}${}".format(
        base64.b64encode(b"0" * 16).decode(), base64.b64encode(b"0" * 8).decode()
    )
    assert not verify_password("x", short)


def test_password_hash_validation():
    with pytest.raises(ValueError):
        hash_password("x", iterations=0)


# --- url_safety (SSRF) ------------------------------------------------------------


def _fake_getaddrinfo(mapping):
    def fake(host, port, type=None, **_kwargs):
        result = mapping.get(host)
        if result is None:
            raise socket.gaierror("name or service not known")
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in result
        ]

    return fake


@pytest.fixture
def dns(monkeypatch):
    def install(mapping):
        monkeypatch.setattr(
            url_safety.socket, "getaddrinfo", _fake_getaddrinfo(mapping)
        )

    return install


def test_ssrf_allows_public_addresses(dns):
    dns({"example.com": ["93.184.216.34"]})
    assert validate_public_url("https://example.com/path") == "https://example.com/path"
    assert is_public_url("http://example.com")


def test_ssrf_rejects_private_and_mixed_addresses(dns):
    dns(
        {
            "internal.example.com": ["10.0.0.5"],
            "mixed.example.com": ["93.184.216.34", "192.168.1.1"],
        }
    )
    assert not is_public_url("http://internal.example.com/")
    assert not is_public_url("http://mixed.example.com/")
    with pytest.raises(ValueError):
        validate_public_url("http://internal.example.com/")


def test_ssrf_rejects_junk_hosts_and_credentials(dns):
    dns({})
    assert not is_public_url("http://localhost/admin")
    assert not is_public_url("http://printer.local/")
    assert not is_public_url("http://metadata.google.internal/")
    assert not is_public_url("http://169.254.169.254/latest/meta-data/")
    assert not is_public_url("https://user:pass@example.com/")
    assert not is_public_url("ftp://example.com/file")
    assert not is_public_url("https:///no-host")
    assert not is_public_url("http://unresolvable.invalid/")


def test_ssrf_allow_private_skips_dns_but_keeps_host_rules(dns):
    dns({})
    assert validate_public_url("http://localhost:9200/x", allow_private=True)
    assert not is_public_url("http://metadata.google.internal/", allow_private=True)
    assert not is_public_url("https://user:pass@example.com/", allow_private=True)


def test_ssrf_link_local_with_zone_id_rejected(dns):
    dns({"v6.example.com": ["fe80::1%eth0"]})
    assert not is_public_url("http://v6.example.com/")


def test_ssrf_multicast_and_mapped_addresses(dns):
    dns(
        {
            "multi.example.com": ["224.0.0.1"],
            "mapped-private.example.com": ["::ffff:10.0.0.1"],
            "mapped-public.example.com": ["::ffff:93.184.216.34"],
        }
    )
    # is_global accepts multicast; fetch targets must be unicast.
    assert not is_public_url("http://multi.example.com/")
    assert not is_public_url("http://mapped-private.example.com/")
    assert is_public_url("http://mapped-public.example.com/")


# --- asgi middleware ---------------------------------------------------------------


async def _null_app(scope, receive, send):
    await send(
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [(b"content-type", b"text/plain")],
        }
    )


def _run_asgi(app, headers):
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": headers,
    }
    sent = []

    async def _send(message):
        sent.append(message)

    async def _receive():
        return {"type": "http.request", "body": b""}

    asyncio.run(app(scope, _receive, _send))
    return sent


def _response_headers(sent):
    return {
        key.decode().lower(): value.decode()
        for key, value in sent[0].get("headers", [])
    }


def test_correlation_middleware_echoes_safe_id():
    app = CorrelationMiddleware(_null_app)
    sent = _run_asgi(app, [(b"x-correlation-id", b"task-42"), (b"host", b"x")])
    headers = _response_headers(sent)
    assert headers["x-correlation-id"] == "task-42"
    assert headers["x-request-id"] == "task-42"


def test_correlation_middleware_replaces_unsafe_or_missing_id():
    app = CorrelationMiddleware(_null_app)
    sent = _run_asgi(app, [(b"x-correlation-id", b"bad\r\ninjected: 1")])
    headers = _response_headers(sent)
    generated = headers["x-correlation-id"]
    assert "\r" not in generated and "\n" not in generated and ":" not in generated
    assert headers["x-request-id"] == generated

    sent = _run_asgi(app, [])
    headers = _response_headers(sent)
    assert headers["x-correlation-id"]
    assert headers["x-request-id"] == headers["x-correlation-id"]


def test_security_headers_middleware_adds_and_preserves():
    async def app_with_frame(scope, receive, send):
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"x-frame-options", b"SAMEORIGIN")],
            }
        )

    sent = _run_asgi(SecurityHeadersMiddleware(app_with_frame), [])
    headers = _response_headers(sent)
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["referrer-policy"] == "no-referrer"
    assert headers["x-frame-options"] == "SAMEORIGIN"  # explicit value preserved


def test_asgi_middlewares_pass_through_non_http():
    async def app(scope, receive, send):
        await send({"type": "lifespan.startup.complete"})

    for middleware in (CorrelationMiddleware, SecurityHeadersMiddleware):
        sent = []

        async def _send(message):
            sent.append(message)

        async def _receive():
            return {"type": "lifespan.startup"}

        asyncio.run(middleware(app)({"type": "lifespan"}, _receive, _send))
        assert sent == [{"type": "lifespan.startup.complete"}]


# --- retry executors ---------------------------------------------------------------


def test_retry_call_succeeds_after_transient_failures():
    attempts = {"count": 0}
    sleeps = []

    def flaky():
        attempts["count"] += 1
        if attempts["count"] < 3:
            raise ConnectionError("down")
        return "ok"

    assert retry_call(flaky, sleep=sleeps.append) == "ok"
    assert attempts["count"] == 3
    assert sleeps == [0.25, 0.5]


def test_retry_call_predicate_and_on_retry():
    seen = []

    def always_fail():
        raise ValueError("nope")

    with pytest.raises(ValueError):
        retry_call(
            always_fail,
            max_attempts=4,
            retry_if=lambda exc: False,
            on_retry=lambda exc, attempt: seen.append(attempt),
            sleep=lambda _: None,
        )
    assert seen == []  # non-retryable: no retries attempted

    with pytest.raises(ValueError):
        retry_call(
            always_fail,
            max_attempts=3,
            on_retry=lambda exc, attempt: seen.append((type(exc).__name__, attempt)),
            sleep=lambda _: None,
        )
    assert seen == [("ValueError", 1), ("ValueError", 2)]


def test_retry_call_default_sleep_resolves_time_sleep_at_call_time(monkeypatch):
    # Regression guard: patching time.sleep must intercept backoff even
    # when no explicit sleep= is passed (def-time binding made the mock
    # ineffective and tests burned real delay).
    delays: list[float] = []
    monkeypatch.setattr(time, "sleep", delays.append)

    def always_fail():
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        retry_call(
            always_fail, max_attempts=3, base_delay_seconds=10.0, max_delay_seconds=15.0
        )
    assert delays == [10.0, 15.0]


def test_retry_call_validation_and_cap():
    with pytest.raises(ValueError):
        retry_call(lambda: None, max_attempts=0)
    sleeps = []
    calls = {"count": 0}

    def fail():
        calls["count"] += 1
        raise RuntimeError("x")

    with pytest.raises(RuntimeError):
        retry_call(
            fail,
            max_attempts=5,
            base_delay_seconds=10.0,
            max_delay_seconds=12.0,
            sleep=sleeps.append,
        )
    assert sleeps == [10.0, 12.0, 12.0, 12.0]


def test_retry_async_mirrors_sync_semantics():
    async def run():
        sleeps = []
        calls = {"count": 0}

        async def flaky():
            calls["count"] += 1
            if calls["count"] < 3:
                raise TimeoutError("slow")
            return "ok"

        async def fake_sleep(delay):
            sleeps.append(delay)

        assert await retry_async(flaky, sleep=fake_sleep) == "ok"
        assert sleeps == [0.25, 0.5]

        async def cancelled():
            raise asyncio.CancelledError

        with pytest.raises(asyncio.CancelledError):
            await retry_async(cancelled, sleep=fake_sleep)

    asyncio.run(run())


# --- redaction: logging helpers -------------------------------------------------------


def test_redacting_filter_scrubs_message_args_and_exc_text():
    record = logging.LogRecord(
        name="t",
        level=logging.WARNING,
        pathname=__file__,
        lineno=1,
        msg="api_key=%s Authorization: Bearer abcdef0123456789",
        args=("supersecretvalue",),
        exc_info=None,
    )
    record.exc_text = "Traceback ... token=supersecretvalue"
    assert RedactingFilter().filter(record) is True
    message = record.getMessage()
    assert "supersecretvalue" not in message
    assert "abcdef0123456789" not in message
    assert "supersecretvalue" not in (record.exc_text or "")


def test_redact_log_event_processor():
    event = {
        "event": "login failed for Bearer abcdef0123456789",
        "password": "hunter2",
        "context": {"api_key": "sk-live-1234567890", "count": 3},
    }
    redacted = redact_log_event(None, "info", event)
    assert "abcdef0123456789" not in redacted["event"]
    assert redacted["password"] == "[REDACTED]"
    assert redacted["context"]["api_key"] == "[REDACTED]"
    assert redacted["context"]["count"] == 3


# --- sse formatting --------------------------------------------------------------------


def test_format_sse_frame_roundtrip():
    frame = format_sse_frame("hello\nworld", event="update", frame_id=7)
    assert frame == "id: 7\nevent: update\ndata: hello\ndata: world\n\n"
    parsed = list(iter_sse_frames(frame.splitlines(keepends=True)))
    assert len(parsed) == 1
    assert parsed[0].data == "hello\nworld"
    assert parsed[0].event == "update"
    assert parsed[0].id == "7"


def test_format_sse_frame_rejects_injection():
    with pytest.raises(ValueError):
        format_sse_frame("x", event="bad\nname")
    with pytest.raises(ValueError):
        format_sse_frame("x", frame_id="bad\r\nid")
    with pytest.raises(ValueError):
        format_sse_frame("x", frame_id="bad\x00id")


def test_format_sse_comment_sanitizes_newlines():
    assert format_sse_comment("keep-alive") == ": keep-alive\n\n"
    assert format_sse_comment("a\nb\rc") == ": a b c\n\n"


# --- text chunking ----------------------------------------------------------------------


def test_chunk_text_boundary_mode_prefers_paragraphs():
    text = "para one is here.\n\npara two follows.\n" + "x" * 50
    chunks = chunk_text(text, 30)
    assert all(0 < len(c) <= 30 for c in chunks)
    assert chunks[0] == "para one is here."


def test_chunk_text_never_truncates_and_handles_empty():
    assert chunk_text("", 10) == []
    text = "word " * 100
    chunks = chunk_text(text, 25)
    assert "".join(chunks).replace(" ", "") == text.replace(" ", "")
    assert all(chunks)


def test_chunk_text_tiny_limits_terminate():
    import random

    rng = random.Random(7)
    alphabet = "ab \ncd\n\nef"
    for limit in (1, 2, 3, 5, 8):
        for _ in range(50):
            text = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 60)))
            chunks = chunk_text(text, limit)
            assert all(0 < len(c) <= limit for c in chunks)


def test_chunk_text_overlap_mode_matches_sliding_window():
    text = "0123456789" * 4
    assert chunk_text(text, 10, overlap=3) == [
        text[i : i + 10] for i in range(0, len(text), 7)
    ]
    assert chunk_text("abc", 2, overlap=1) == ["ab", "bc", "c"]


def test_chunk_text_max_chunks_and_validation():
    with pytest.raises(ValueError, match="would produce"):
        chunk_text("x" * 1000, 10, max_chunks=5)
    with pytest.raises(ValueError):
        chunk_text("x", 0)
    with pytest.raises(ValueError):
        chunk_text("x", 5, overlap=5)
    with pytest.raises(ValueError):
        chunk_text("x", 5, max_chunks=0)


# --- search: SearXNG parsing --------------------------------------------------------------


def test_parse_searxng_results_maps_and_dedupes():
    payload = {
        "results": [
            {
                "title": "One",
                "url": "https://example.com/a",
                "content": "first snippet",
                "publishedDate": "2026-01-01",
            },
            {
                "title": "Dup",
                "url": "https://example.com/a",
                "content": "duplicate",
            },
            {"title": "No URL", "content": "skip me"},
            {
                "title": "Two",
                "url": "https://news.example.org/b",
                "content": "second",
            },
            "garbage",
        ]
    }
    results = parse_searxng_results(payload, limit=8)
    assert [r.url for r in results] == [
        "https://example.com/a",
        "https://news.example.org/b",
    ]
    assert results[0].snippet == "first snippet"
    assert results[0].published_at == "2026-01-01"
    assert results[0].source == "example.com"


def test_parse_searxng_results_garbage_payloads():
    assert parse_searxng_results(None) == []
    assert parse_searxng_results({}) == []
    assert parse_searxng_results({"results": "nope"}) == []
    assert parse_searxng_results({"results": []}) == []


# --- providers: usage normalization ---------------------------------------------------------


def test_normalize_usage_extracts_cached_and_reasoning():
    usage = normalize_usage(
        {
            "prompt_tokens": 100,
            "completion_tokens": 40,
            "prompt_tokens_details": {"cached_tokens": 25},
            "completion_tokens_details": {"reasoning_tokens": 9},
        }
    )
    assert usage.input_tokens == 100
    assert usage.output_tokens == 40
    assert usage.total_tokens == 140
    assert usage.cached_tokens == 25
    assert usage.reasoning_tokens == 9


def test_normalize_usage_tolerates_garbage_without_raising():
    usage = normalize_usage(
        {
            "prompt_tokens": "not-a-number",
            "completion_tokens": None,
            "total_tokens": "x",
        }
    )
    assert usage.input_tokens == 0
    assert usage.output_tokens == 0
    assert usage.total_tokens == 0
    assert normalize_usage(None).total_tokens == 0


def test_ssrf_invalid_port_fails_with_clear_message(dns):
    dns({"example.com": ["93.184.216.34"]})
    with pytest.raises(ValueError, match="URL port is invalid"):
        validate_public_url("http://example.com:99999/")
    assert not is_public_url("http://example.com:99999/")
    assert not is_public_url("http://example.com:notaport/")


def test_redacting_filter_redacts_exc_info_traceback():
    try:
        raise RuntimeError("token=supersecretvalue exploded")
    except RuntimeError:
        record = logging.LogRecord(
            name="t",
            level=logging.ERROR,
            pathname=__file__,
            lineno=1,
            msg="failed",
            args=(),
            exc_info=__import__("sys").exc_info(),
        )
    assert RedactingFilter().filter(record) is True
    assert record.exc_text is not None
    assert "supersecretvalue" not in record.exc_text
    # A handler formatter must pick up the pre-redacted exc_text.
    rendered = logging.Formatter("%(message)s").format(record)
    assert "supersecretvalue" not in rendered


def test_format_sse_frame_normalizes_cr_line_endings():
    frame = format_sse_frame("a\r\nb\rc")
    assert frame == "data: a\ndata: b\ndata: c\n\n"
    parsed = list(iter_sse_frames(frame.splitlines(keepends=True)))
    assert parsed[0].data == "a\nb\nc"


# --- credentials: Fernet wrapper -----------------------------------------------------


def test_fernet_cipher_roundtrip_and_prefixed_format():
    pytest.importorskip("cryptography")
    from jarvis_core import FernetCipher, derive_key_from_passphrase

    cipher = FernetCipher(FernetCipher.generate_key())
    token = cipher.encrypt("s3cret")
    assert cipher.decrypt(token) == "s3cret"
    prefixed = cipher.encrypt_prefixed("s3cret")
    assert prefixed.startswith("enc::")
    assert cipher.decrypt_prefixed(prefixed) == "s3cret"
    assert (
        cipher.decrypt_prefixed("legacy-plain", allow_legacy_plaintext=True)
        == "legacy-plain"
    )
    with pytest.raises(ValueError):
        cipher.decrypt("not-a-token")
    with pytest.raises(ValueError):
        cipher.decrypt_prefixed("legacy-plain")
    assert FernetCipher.is_valid_key(FernetCipher.generate_key())
    assert not FernetCipher.is_valid_key("not-a-key")
    # Passphrase derivation is deterministic (Newsroom legacy scheme).
    assert derive_key_from_passphrase("pw") == derive_key_from_passphrase("pw")
    derived = FernetCipher(derive_key_from_passphrase("pw"))
    assert derived.decrypt(derived.encrypt("x")) == "x"


# --- tokens: reservation persistence round-trip -------------------------------------


def test_token_ledger_reservations_survive_save_load(tmp_path):
    from jarvis_core import TokenLedger

    ledger = TokenLedger()
    reservation = ledger.reserve("agent-1", 100, 50)
    path = tmp_path / "ledger.json"
    ledger.save(path)

    loaded = TokenLedger.load(path)
    assert reservation.id in loaded._reservations
    assert loaded._reservations[reservation.id].input_tokens == 100
    # Semantic check: the restored reservation still counts against budget.
    assert loaded.totals(include_reserved=True).input_tokens == 100


def test_token_ledger_loads_legacy_reservations_key(tmp_path):
    from jarvis_core import TokenLedger

    path = tmp_path / "legacy.json"
    path.write_text(
        '{"version": 1, "budget": {}, "entries": [], "usage_events": [],'
        ' "reserved": {"input_tokens": 999},'
        ' "_reservations": {"r-1": {"id": "r-1", "agent": "a",'
        ' "input_tokens": 7, "output_tokens": 3}}}',
        encoding="utf-8",
    )
    loaded = TokenLedger.load(path)
    assert loaded._reservations["r-1"].input_tokens == 7


# --- protocol Usage delegation + contracts alias -------------------------------------


def test_protocol_usage_from_mapping_uses_normalizer():
    from jarvis_core import ProtocolUsage

    usage = ProtocolUsage.from_mapping(
        {
            "prompt_tokens": 10,
            "completion_tokens": "20",
            "prompt_tokens_details": {"cached_tokens": 4},
            "cost_usd": 0.25,
        }
    )
    assert usage is not None
    assert usage.input_tokens == 10
    assert usage.output_tokens == 20
    assert usage.total_tokens == 30
    assert usage.cached_input_tokens == 4
    assert usage.cost_usd == 0.25
    assert ProtocolUsage.from_mapping(None) is None


def test_capability_descriptor_is_protocol_capability_alias():
    from jarvis_core.contracts import CapabilityDescriptor
    from jarvis_core.protocol import Capability

    assert CapabilityDescriptor is Capability
    descriptor = CapabilityDescriptor(name="chat", features=frozenset({"streaming"}))
    assert descriptor.supports(["streaming"])
    assert not descriptor.supports(["embeddings"])
