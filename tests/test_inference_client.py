import io
import json
from urllib.error import HTTPError

import pytest

from jarvis_core import InferenceClient, InferenceClientError, InferenceConfig


class FakeResponse:
    def __init__(self, body: bytes, *, headers=None, lines=None):
        self.body = body
        self.headers = headers or {}
        self.lines = lines or []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self, limit=-1):
        return self.body[:limit]

    def __iter__(self):
        return iter(self.lines)


def test_config_normalizes_url_and_builds_auth_headers():
    config = InferenceConfig(
        base_url=" http://inference:8080/v1/ ",
        api_key="secret",
        timeout=15,
    )

    assert config.base_url == "http://inference:8080/v1"
    assert config.endpoint("/models") == "http://inference:8080/v1/models"
    assert config.headers()["Authorization"] == "Bearer secret"
    assert config.headers()["User-Agent"] == "jarvis-agent-core"


def test_config_rejects_invalid_url_and_timeout():
    with pytest.raises(ValueError, match="base_url"):
        InferenceConfig(base_url="")
    with pytest.raises(ValueError, match="http://"):
        InferenceConfig(base_url="inference:8080/v1")
    with pytest.raises(ValueError, match="positive"):
        InferenceConfig(base_url="http://inference/v1", timeout=0)


def test_config_loads_canonical_env_and_legacy_fallback(monkeypatch):
    monkeypatch.setenv("INFERENCE_BASE_URL", "http://inference:8080/v1")
    monkeypatch.setenv("INFERENCE_API_KEY", "primary")
    monkeypatch.setenv("INFERENCE_TIMEOUT_SECONDS", "42")
    config = InferenceConfig.from_env()

    assert config.base_url == "http://inference:8080/v1"
    assert config.api_key == "primary"
    assert config.timeout == 42

    monkeypatch.delenv("INFERENCE_BASE_URL")
    monkeypatch.delenv("INFERENCE_API_KEY")
    monkeypatch.setenv("JARVIS_BASE_URL", "http://legacy/v1")
    monkeypatch.setenv("JARVIS_API_KEY", "legacy")
    config = InferenceConfig.from_env()
    assert config.base_url == "http://legacy/v1"
    assert config.api_key == "legacy"


def test_list_models_uses_shared_endpoint_and_auth():
    captured = {}

    def opener(request, timeout):
        captured["url"] = request.full_url
        captured["auth"] = request.get_header("Authorization")
        captured["timeout"] = timeout
        return FakeResponse(
            b'{"object":"list","data":[{"id":"qwen3:1.7b"}]}',
            headers={"X-Request-ID": "req-123"},
        )

    client = InferenceClient(
        InferenceConfig("http://inference:8080/v1", "secret", 9),
        opener=opener,
    )
    assert client.list_models() == [{"id": "qwen3:1.7b"}]
    assert captured == {
        "url": "http://inference:8080/v1/models",
        "auth": "Bearer secret",
        "timeout": 9,
    }


def test_model_roles_and_routing_resolve():
    calls = []

    def opener(request, timeout):
        calls.append(
            (
                request.get_method(),
                request.full_url,
                json.loads(request.data.decode()) if request.data else None,
            )
        )
        if request.full_url.endswith("/model-roles"):
            return FakeResponse(
                b'{"roles":{"smaller":"local-chat","coding":"local-chat","remote":null},"workloads":{},"policies":["local_only"]}'
            )
        return FakeResponse(
            b'{"decision":{"selected_model":"local-chat","policy":"local_only","local":true}}'
        )

    client = InferenceClient(
        InferenceConfig("http://inference:8080/v1", "secret", 9), opener=opener
    )
    roles = client.model_roles()
    decision = client.resolve_routing(workload="scheduled_automation")
    assert roles["roles"]["smaller"] == "local-chat"
    assert decision["decision"]["policy"] == "local_only"
    assert calls[0][0] == "GET"
    assert calls[0][1].endswith("/v1/model-roles")
    assert calls[1][0] == "POST"
    assert calls[1][2]["workload"] == "scheduled_automation"


def test_complete_serializes_openai_compatible_payload():
    captured = {}

    def opener(request, timeout):
        captured["request"] = request
        captured["timeout"] = timeout
        return FakeResponse(b'{"choices":[{"message":{"content":"ok"}}]}')

    client = InferenceClient(
        InferenceConfig("http://inference/v1", "key"), opener=opener
    )
    result = client.complete(
        model="qwen3:1.7b",
        messages=[{"role": "user", "content": "hello"}],
        tools=[{"type": "function", "function": {"name": "search"}}],
        max_tokens=256,
        temperature=0,
    )

    request = captured["request"]
    assert request.full_url == "http://inference/v1/chat/completions"
    assert request.get_method() == "POST"
    assert request.get_header("Authorization") == "Bearer key"
    assert captured["timeout"] == 120
    assert json.loads(request.data) == {
        "model": "qwen3:1.7b",
        "messages": [{"role": "user", "content": "hello"}],
        "stream": False,
        "tools": [{"type": "function", "function": {"name": "search"}}],
        "max_tokens": 256,
        "temperature": 0,
    }
    assert result["choices"][0]["message"]["content"] == "ok"


def test_stream_decodes_sse_and_stops_at_done():
    captured = {}

    def opener(request, timeout):
        captured["accept"] = request.get_header("Accept")
        return FakeResponse(
            b"",
            lines=[
                b": heartbeat\n",
                b'data: {"choices":[{"delta":{"content":"hello"}}]}\n',
                b"data: [DONE]\n",
                b'data: {"choices":[{"delta":{"content":"ignored"}}]}\n',
            ],
        )

    client = InferenceClient(InferenceConfig("http://inference/v1"), opener=opener)
    events = list(
        client.stream(model="qwen3:1.7b", messages=[{"role": "user", "content": "hi"}])
    )
    assert captured["accept"] == "text/event-stream"
    assert len(events) == 1
    assert events[0]["choices"][0]["delta"]["content"] == "hello"


def test_stream_deadline_is_idle_not_wall_clock(monkeypatch):
    # Total elapsed (250s) exceeds the 120s timeout, but every inter-chunk
    # gap is within it: an idle deadline completes, a wall-clock one fails.
    import jarvis_core.inference_client as inference_client_module

    clock = iter([0.0, 0.0, 100.0, 200.0, 250.0])
    monkeypatch.setattr(inference_client_module.time, "monotonic", lambda: next(clock))

    def opener(_request, timeout):
        return FakeResponse(
            b"",
            lines=[
                b'data: {"choices":[{"delta":{"content":"a"}}]}\n',
                b'data: {"choices":[{"delta":{"content":"b"}}]}\n',
                b"data: [DONE]\n",
            ],
        )

    client = InferenceClient(InferenceConfig("http://inference/v1"), opener=opener)
    events = list(
        client.stream(
            model="qwen3:1.7b",
            messages=[{"role": "user", "content": "hi"}],
            timeout=120,
        )
    )
    assert [e["choices"][0]["delta"]["content"] for e in events] == ["a", "b"]


def test_non_streaming_timeout_is_non_retryable():
    from urllib.error import URLError

    def opener(_request, timeout):
        raise URLError(TimeoutError("read timed out"))

    client = InferenceClient(InferenceConfig("http://inference/v1"), opener=opener)
    with pytest.raises(InferenceClientError) as caught:
        client.complete(
            model="qwen3:1.7b", messages=[{"role": "user", "content": "hi"}]
        )

    assert caught.value.retryable is False
    assert caught.value.status_code is None


def test_http_errors_expose_status_request_id_and_retryability():
    def opener(_request, timeout):
        raise HTTPError(
            "http://inference/v1/models",
            503,
            "unavailable",
            {"X-Request-ID": "req-503"},
            io.BytesIO(b'{"detail":"busy"}'),
        )

    client = InferenceClient(InferenceConfig("http://inference/v1"), opener=opener)
    with pytest.raises(InferenceClientError) as caught:
        client.list_models()

    assert caught.value.status_code == 503
    assert caught.value.request_id == "req-503"
    assert caught.value.retryable is True


def test_timeout_is_not_replayed_by_shared_inference_client():
    calls = []

    def opener(_request, timeout):
        calls.append(timeout)
        raise TimeoutError("read timed out after server may have accepted request")

    client = InferenceClient(
        InferenceConfig("http://inference/v1", timeout=3), opener=opener
    )
    with pytest.raises(InferenceClientError):
        client.complete(
            model="qwen3:1.7b", messages=[{"role": "user", "content": "hello"}]
        )
    assert calls == [3]


@pytest.mark.parametrize(
    ("status", "retryable"),
    [(408, False), (504, False), (429, True)],
)
def test_ambiguous_http_timeouts_are_not_retryable(status, retryable):
    def opener(_request, timeout):
        raise HTTPError(
            "http://inference/v1/models",
            status,
            "gateway response",
            {"X-Request-ID": f"req-{status}"},
            io.BytesIO(b'{"detail":"gateway response"}'),
        )

    client = InferenceClient(InferenceConfig("http://inference/v1"), opener=opener)
    with pytest.raises(InferenceClientError) as caught:
        client.list_models()
    assert caught.value.status_code == status
    assert caught.value.retryable is retryable


def test_closing_stream_releases_http_response_for_cancellation():
    class ClosableResponse(FakeResponse):
        def __init__(self):
            super().__init__(
                b"",
                lines=[
                    b'data: {"choices":[{"delta":{"content":"first"}}]}',
                    b'data: {"choices":[{"delta":{"content":"second"}}]}',
                ],
            )
            self.closed = False

        def __exit__(self, *_args):
            self.closed = True

    response = ClosableResponse()
    client = InferenceClient(
        InferenceConfig("http://inference/v1"),
        opener=lambda _request, timeout: response,
    )
    stream = client.stream(
        model="qwen3:1.7b", messages=[{"role": "user", "content": "hello"}]
    )
    next(stream)
    stream.close()
    assert response.closed


def test_explicit_queue_timeout_is_retried_once_with_retry_after(monkeypatch):
    calls = []
    sleeps = []

    def opener(request, timeout):
        calls.append(request)
        if len(calls) == 1:
            raise HTTPError(
                request.full_url,
                429,
                "queue timeout",
                {
                    "X-Request-ID": "req-queue",
                    "Retry-After": "0",
                },
                io.BytesIO(
                    b'{"detail":{"code":"QUEUE_TIMEOUT","message":"queue wait expired","retryable":true}}'
                ),
            )
        return FakeResponse(b'{"choices":[{"message":{"content":"ok"}}]}')

    monkeypatch.setattr("jarvis_core.inference_client.time.sleep", sleeps.append)
    monkeypatch.setattr("jarvis_core.inference_client.random.uniform", lambda _a, _b: 0)
    client = InferenceClient(InferenceConfig("http://inference/v1"), opener=opener)

    result = client.complete(
        model="qwen3:1.7b",
        messages=[{"role": "user", "content": "hello"}],
    )

    assert len(calls) == 2
    assert sleeps == [0]
    assert result["choices"][0]["message"]["content"] == "ok"


def test_queue_retry_budget_is_bounded(monkeypatch):
    calls = []

    def opener(request, timeout):
        calls.append(request)
        raise HTTPError(
            request.full_url,
            429,
            "queue timeout",
            {"Retry-After": "0"},
            io.BytesIO(
                b'{"detail":{"code":"QUEUE_TIMEOUT","message":"busy","retryable":true}}'
            ),
        )

    monkeypatch.setattr("jarvis_core.inference_client.time.sleep", lambda _delay: None)
    client = InferenceClient(InferenceConfig("http://inference/v1"), opener=opener)

    with pytest.raises(InferenceClientError) as caught:
        client.complete(
            model="qwen3:1.7b",
            messages=[{"role": "user", "content": "hello"}],
        )

    assert len(calls) == 2
    assert caught.value.error_code == "QUEUE_TIMEOUT"
    assert caught.value.retry_after == 0


def test_structured_504_remains_non_retryable_even_if_gateway_marks_retryable():
    def opener(_request, timeout):
        raise HTTPError(
            "http://inference/v1/chat/completions",
            504,
            "generation timed out",
            {"Retry-After": "1"},
            io.BytesIO(
                b'{"detail":{"code":"MODEL_TIMEOUT","message":"generation timed out","retryable":true}}'
            ),
        )

    client = InferenceClient(InferenceConfig("http://inference/v1"), opener=opener)
    with pytest.raises(InferenceClientError) as caught:
        client.complete(
            model="qwen3:1.7b",
            messages=[{"role": "user", "content": "hello"}],
        )

    assert caught.value.status_code == 504
    assert caught.value.retryable is False
    assert caught.value.error_code == "MODEL_TIMEOUT"


def test_stream_retries_explicit_queue_rejection_before_receiving_events(monkeypatch):
    calls = []

    def opener(request, timeout):
        calls.append(request)
        if len(calls) == 1:
            raise HTTPError(
                request.full_url,
                429,
                "queue timeout",
                {"Retry-After": "0"},
                io.BytesIO(
                    b'{"detail":{"code":"QUEUE_TIMEOUT","message":"busy","retryable":true}}'
                ),
            )
        return FakeResponse(
            b"",
            lines=[
                b'data: {"choices":[{"delta":{"content":"ok"}}]}\n',
                b"data: [DONE]\n",
            ],
        )

    monkeypatch.setattr("jarvis_core.inference_client.time.sleep", lambda _delay: None)
    client = InferenceClient(InferenceConfig("http://inference/v1"), opener=opener)
    events = list(
        client.stream(
            model="qwen3:1.7b",
            messages=[{"role": "user", "content": "hello"}],
        )
    )

    assert len(calls) == 2
    assert events[0]["choices"][0]["delta"]["content"] == "ok"


def test_stream_read_failure_after_partial_output_is_not_retryable():
    calls = []

    class BrokenResponse(FakeResponse):
        def __iter__(self):
            yield b'data: {"choices":[{"delta":{"content":"partial"}}]}\n'
            raise OSError("connection reset")

    def opener(request, timeout):
        calls.append(request)
        return BrokenResponse(b"")

    client = InferenceClient(InferenceConfig("http://inference/v1"), opener=opener)
    stream = client.stream(
        model="qwen3:1.7b",
        messages=[{"role": "user", "content": "hello"}],
    )

    with pytest.raises(InferenceClientError) as caught:
        list(stream)

    assert len(calls) == 1
    assert caught.value.retryable is False


def test_structured_sse_error_becomes_non_retryable_client_error():
    calls = []

    def opener(request, timeout):
        calls.append(request)
        return FakeResponse(
            b"",
            lines=[
                b'data: {"error":{"code":"MODEL_TIMEOUT","message":"generation timed out","retryable":true,"request_id":"req-1"}}\n',
                b"data: [DONE]\n",
            ],
        )

    client = InferenceClient(InferenceConfig("http://inference/v1"), opener=opener)
    with pytest.raises(InferenceClientError) as caught:
        list(
            client.stream(
                model="qwen3:1.7b",
                messages=[{"role": "user", "content": "hello"}],
            )
        )

    assert len(calls) == 1
    assert caught.value.error_code == "MODEL_TIMEOUT"
    assert caught.value.request_id == "req-1"
    assert caught.value.retryable is False


def test_retry_after_sleep_is_capped_per_attempt(monkeypatch):
    """Retry-After: 86400 must not block the caller for a day."""
    sleeps = []

    def opener(request, timeout):
        raise HTTPError(
            request.full_url,
            429,
            "queue timeout",
            {"Retry-After": "86400"},
            io.BytesIO(
                b'{"detail":{"code":"QUEUE_TIMEOUT","message":"busy","retryable":true}}'
            ),
        )

    monkeypatch.setattr("jarvis_core.inference_client.time.sleep", sleeps.append)
    monkeypatch.setattr("jarvis_core.inference_client.random.uniform", lambda _a, _b: 0)
    client = InferenceClient(InferenceConfig("http://inference/v1"), opener=opener)

    with pytest.raises(InferenceClientError):
        client.complete(
            model="qwen3:1.7b", messages=[{"role": "user", "content": "hello"}]
        )

    assert sleeps == [30.0]


def test_retry_deadline_stops_sleeping_beyond_the_time_budget(monkeypatch):
    """A delay that would blow the total retry deadline raises immediately."""
    sleeps = []

    def opener(request, timeout):
        raise HTTPError(
            request.full_url,
            429,
            "queue timeout",
            {"Retry-After": "120"},
            io.BytesIO(
                b'{"detail":{"code":"QUEUE_TIMEOUT","message":"busy","retryable":true}}'
            ),
        )

    monkeypatch.setattr("jarvis_core.inference_client.time.sleep", sleeps.append)
    monkeypatch.setattr("jarvis_core.inference_client.random.uniform", lambda _a, _b: 0)
    client = InferenceClient(
        InferenceConfig("http://inference/v1", retry_deadline_seconds=1.0),
        opener=opener,
    )

    with pytest.raises(InferenceClientError) as caught:
        client.complete(
            model="qwen3:1.7b", messages=[{"role": "user", "content": "hello"}]
        )

    assert sleeps == []
    assert caught.value.error_code == "QUEUE_TIMEOUT"


def test_config_validates_retry_bounds():
    with pytest.raises(ValueError):
        InferenceConfig("http://inference/v1", retry_deadline_seconds=0)
    with pytest.raises(ValueError):
        InferenceConfig("http://inference/v1", retry_sleep_cap_seconds=-1.0)


def test_options_cannot_flip_the_stream_transport():
    client = InferenceClient(
        InferenceConfig("http://inference/v1"),
        opener=lambda _request, timeout: FakeResponse(b"{}"),
    )

    with pytest.raises(TypeError):
        client.complete(
            model="qwen3:1.7b",
            messages=[{"role": "user", "content": "hello"}],
            stream=True,
        )


def test_options_cannot_override_the_model():
    client = InferenceClient(
        InferenceConfig("http://inference/v1"),
        opener=lambda _request, timeout: FakeResponse(b"{}"),
    )

    with pytest.raises(TypeError):
        client.embeddings(model="embed-1", inputs="hello", **{"model": "other"})  # noqa: PLE1132, PIE804 - deliberate duplicate kwarg must raise TypeError


def test_openai_error_envelope_triggers_queue_retry(monkeypatch):
    """The gateway's {"error": {...}} envelope must drive queue retries (0.18.1)."""
    calls = []
    sleeps = []

    def opener(request, timeout):
        calls.append(request)
        if len(calls) == 1:
            raise HTTPError(
                request.full_url,
                429,
                "queue timeout",
                {"X-Request-ID": "req-openai", "Retry-After": "0"},
                io.BytesIO(
                    b'{"error":{"code":"QUEUE_TIMEOUT","message":"busy","retryable":true}}'
                ),
            )
        return FakeResponse(b'{"choices":[{"message":{"content":"ok"}}]}')

    monkeypatch.setattr("jarvis_core.inference_client.time.sleep", sleeps.append)
    monkeypatch.setattr("jarvis_core.inference_client.random.uniform", lambda _a, _b: 0)
    client = InferenceClient(InferenceConfig("http://inference/v1"), opener=opener)

    result = client.complete(
        model="qwen3:1.7b",
        messages=[{"role": "user", "content": "hello"}],
    )

    assert len(calls) == 2
    assert result["choices"][0]["message"]["content"] == "ok"


def test_openai_error_envelope_is_parsed_without_retry():
    def opener(request, timeout):
        raise HTTPError(
            request.full_url,
            503,
            "backend down",
            {"X-Request-ID": "req-1"},
            io.BytesIO(b'{"error":{"code":"BACKEND_ERROR","message":"boom"}}'),
        )

    client = InferenceClient(InferenceConfig("http://inference/v1"), opener=opener)

    with pytest.raises(InferenceClientError) as caught:
        client.complete(
            model="qwen3:1.7b",
            messages=[{"role": "user", "content": "hello"}],
        )

    assert caught.value.error_code == "BACKEND_ERROR"
    assert "boom" in str(caught.value)
    assert caught.value.request_id == "req-1"
