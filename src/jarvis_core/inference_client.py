"""Shared client for the Jarvis OpenAI-compatible inference gateway.

This module owns endpoint configuration, authentication, HTTP error handling,
model discovery, completion/streaming and embedding protocol behavior. It uses
only the Python standard library so both the Jarvis CLI and AI Stack can share
the same implementation without coupling Core to either application.
"""

from __future__ import annotations

import json
import os
import random
import time
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request

from .http_keepalive import default_opener

DEFAULT_TIMEOUT_SECONDS = 120.0
MAX_RESPONSE_BYTES = 16 * 1024 * 1024
MAX_ERROR_BYTES = 16 * 1024
MAX_RETRY_SLEEP_SECONDS = 30.0
DEFAULT_RETRY_DEADLINE_SECONDS = 60.0
QUEUE_REJECTION_CODES = frozenset({"QUEUE_TIMEOUT", "QUEUE_FULL"})
RESERVED_OPTION_KEYS = frozenset({"model", "stream"})


class InferenceClientError(RuntimeError):
    """A transport or protocol error returned by the inference gateway."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        request_id: str | None = None,
        retryable: bool = False,
        error_code: str | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.request_id = request_id
        self.retryable = retryable
        self.error_code = error_code
        self.retry_after = retry_after


@dataclass(frozen=True)
class InferenceConfig:
    """Connection settings shared by every inference consumer."""

    base_url: str
    api_key: str = ""
    timeout: float = DEFAULT_TIMEOUT_SECONDS
    user_agent: str = "jarvis-agent-core"
    queue_retries: int = 1
    queue_retry_backoff_seconds: float = 0.5
    retry_sleep_cap_seconds: float = MAX_RETRY_SLEEP_SECONDS
    retry_deadline_seconds: float = DEFAULT_RETRY_DEADLINE_SECONDS
    cancel_token: str | None = None

    def __post_init__(self) -> None:
        normalized = self.base_url.strip().rstrip("/")
        if not normalized:
            raise ValueError("Inference base_url is required")
        if not normalized.startswith(("http://", "https://")):
            raise ValueError("Inference base_url must use http:// or https://")
        if self.timeout <= 0:
            raise ValueError("Inference timeout must be positive")
        if self.queue_retries < 0 or self.queue_retries > 3:
            raise ValueError("Inference queue retries must be between 0 and 3")
        if self.queue_retry_backoff_seconds < 0:
            raise ValueError("Inference queue retry backoff cannot be negative")
        if self.retry_sleep_cap_seconds < 0:
            raise ValueError("Inference retry sleep cap cannot be negative")
        if self.retry_deadline_seconds <= 0:
            raise ValueError("Inference retry deadline must be positive")
        object.__setattr__(self, "base_url", normalized)

    @classmethod
    def from_env(
        cls,
        *,
        base_url_env: str = "INFERENCE_BASE_URL",
        api_key_env: str = "INFERENCE_API_KEY",
        timeout_env: str = "INFERENCE_TIMEOUT_SECONDS",
        user_agent: str = "jarvis-agent-core",
    ) -> InferenceConfig:
        """Load the canonical gateway configuration from environment variables."""
        base_url = os.getenv(base_url_env, "").strip()
        if not base_url:
            base_url = os.getenv("JARVIS_BASE_URL", "").strip()
        api_key = os.getenv(api_key_env, "").strip()
        if not api_key:
            api_key = os.getenv("JARVIS_API_KEY", "").strip()
        timeout_value = os.getenv(timeout_env, str(DEFAULT_TIMEOUT_SECONDS))
        try:
            timeout = float(timeout_value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{timeout_env} must be a positive number") from exc
        return cls(
            base_url=base_url,
            api_key=api_key,
            timeout=timeout,
            user_agent=user_agent,
            queue_retries=int(os.getenv("INFERENCE_QUEUE_RETRIES", "1")),
            queue_retry_backoff_seconds=float(
                os.getenv("INFERENCE_QUEUE_RETRY_BACKOFF_SECONDS", "0.5")
            ),
        )

    def headers(self, *, accept: str = "application/json") -> dict[str, str]:
        """Return standard gateway headers without mutating shared state."""
        headers = {
            "Accept": accept,
            "Content-Type": "application/json",
            "User-Agent": self.user_agent,
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def endpoint(self, path: str) -> str:
        """Build an endpoint URL relative to the configured API base URL."""
        return f"{self.base_url}/{path.lstrip('/')}"


class InferenceClient:
    """Dependency-free client for the versioned Jarvis inference API.

    The configured base URL should include the API prefix, usually
    http://inference-host:8080/v1. The client retries only explicit queue
    rejections, which guarantee that generation was not admitted. Ambiguous
    transport and generation timeouts are never replayed.
    """

    def __init__(self, config: InferenceConfig, *, opener=None) -> None:
        self.config = config
        # CORE-12: default to persistent connections instead of a fresh
        # TCP/TLS handshake per request. Injecting an opener keeps the old
        # per-request `urlopen` behavior (tests and custom transports).
        self._opener = opener if opener is not None else default_opener()

    def close(self) -> None:
        """Release pooled keep-alive connections (no-op for stateless openers)."""
        close = getattr(self._opener, "close", None)
        if close is not None:
            close()

    def _queue_retry_delay(self, error: InferenceClientError) -> float:
        """Return the bounded delay before the next queue-admission retry.

        Honors ``Retry-After`` but always caps a single sleep so an upstream
        value like ``Retry-After: 86400`` cannot block the caller for a day.
        """
        delay = min(error.retry_after or 0.0, self.config.retry_sleep_cap_seconds)
        jitter = random.uniform(0.0, self.config.queue_retry_backoff_seconds)
        return min(delay + jitter, max(0.0, self.config.retry_sleep_cap_seconds))

    @classmethod
    def from_env(cls, **config_kwargs: Any) -> InferenceClient:
        """Create a client from the shared environment-variable contract."""
        return cls(InferenceConfig.from_env(**config_kwargs))

    def list_models(self) -> list[dict[str, Any]]:
        """Return the gateway's OpenAI-compatible model catalog."""
        payload = self._request("GET", "models")
        data = payload.get("data")
        if not isinstance(data, list):
            raise InferenceClientError("Inference /models response has no data list")
        return [item for item in data if isinstance(item, dict)]

    def capabilities(self) -> dict[str, Any]:
        """Return the gateway's capability and protocol declaration."""
        payload = self._request("GET", "capabilities")
        if not isinstance(payload, dict):
            raise InferenceClientError(
                "Inference capabilities response is not an object"
            )
        return payload

    def model_roles(self) -> dict[str, Any]:
        """Return configured model roles/workloads/policies (no secrets)."""
        payload = self._request("GET", "model-roles")
        if not isinstance(payload, dict):
            raise InferenceClientError(
                "Inference /model-roles response is not an object"
            )
        return payload

    def resolve_routing(
        self,
        *,
        model: str | None = None,
        model_role: str | None = None,
        workload: str | None = None,
        routing_policy: str | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        """Resolve role/workload/policy to a gateway routing decision (no execution)."""
        body: dict[str, Any] = {}
        if model is not None:
            body["model"] = model
        if model_role is not None:
            body["model_role"] = model_role
        if workload is not None:
            body["workload"] = workload
        if routing_policy is not None:
            body["routing_policy"] = routing_policy
        payload = self._request("POST", "routing/resolve", body, timeout=timeout)
        if not isinstance(payload, dict):
            raise InferenceClientError(
                "Inference /routing/resolve response is not an object"
            )
        return payload

    def complete(
        self,
        *,
        model: str,
        messages: Sequence[Mapping[str, Any]],
        tools: Sequence[Mapping[str, Any]] | None = None,
        max_tokens: int | None = None,
        timeout: float | None = None,
        **options: Any,
    ) -> dict[str, Any]:
        """Create one non-streaming chat completion."""
        payload: dict[str, Any] = {
            "model": model,
            "messages": [dict(message) for message in messages],
            "stream": False,
        }
        if tools is not None:
            payload["tools"] = [dict(tool) for tool in tools]
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        self._merge_options(payload, options)
        result = self._request("POST", "chat/completions", payload, timeout=timeout)
        # Record usage event for observability
        usage = result.get("usage")
        if usage:
            from .tokens import TokenLedger

            ledger: TokenLedger | None = getattr(self, "_ledger", None)
            if ledger is not None:
                ledger.record_usage_event(
                    {
                        "kind": "model_completion",
                        "model": model,
                        "input_tokens": usage.get("prompt_tokens", 0)
                        + usage.get("cached_input_tokens", 0),
                        "output_tokens": usage.get("completion_tokens", 0),
                        "total_tokens": usage.get("total_tokens", 0),
                        "retryable": result.get("retryable", False),
                    }
                )
        return result

    def stream(
        self,
        *,
        model: str,
        messages: Sequence[Mapping[str, Any]],
        tools: Sequence[Mapping[str, Any]] | None = None,
        max_tokens: int | None = None,
        timeout: float | None = None,
        **options: Any,
    ) -> Iterator[dict[str, Any]]:
        """Yield decoded SSE events, retrying only explicit pre-admission rejections."""
        payload: dict[str, Any] = {
            "model": model,
            "messages": [dict(message) for message in messages],
            "stream": True,
        }
        if tools is not None:
            payload["tools"] = [dict(tool) for tool in tools]
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        self._merge_options(payload, options)
        effective_timeout = timeout or self.config.timeout
        response = None
        retry_deadline = time.monotonic() + self.config.retry_deadline_seconds
        for attempt in range(self.config.queue_retries + 1):
            request = Request(
                self.config.endpoint("chat/completions"),
                data=json.dumps(payload).encode("utf-8"),
                headers=self.config.headers(accept="text/event-stream"),
                method="POST",
            )
            try:
                response = self._opener(request, timeout=effective_timeout)
                break
            except HTTPError as exc:
                detail = exc.read(MAX_ERROR_BYTES).decode(errors="replace")
                error = self._http_error(exc, detail)
                delay = self._queue_retry_delay(error)
                if (
                    error.error_code not in QUEUE_REJECTION_CODES
                    or attempt >= self.config.queue_retries
                    or time.monotonic() + delay > retry_deadline
                ):
                    raise error from exc
                time.sleep(delay)
            except (URLError, OSError, TimeoutError) as exc:
                reason = getattr(exc, "reason", None)
                ambiguous_timeout = isinstance(exc, TimeoutError) or isinstance(
                    reason, TimeoutError
                )
                raise InferenceClientError(
                    f"Could not reach inference endpoint: {exc}",
                    retryable=not ambiguous_timeout,
                ) from exc
        if response is None:
            raise InferenceClientError("Inference queue retry budget exhausted")
        with response:
            total_bytes = 0
            effective_timeout = timeout or self.config.timeout
            # Idle deadline, not wall-clock: reset on every received line so
            # long-but-progressing generations (big tasks) are bounded by
            # stalls between chunks, never by total duration. The response
            # size cap above still bounds total output.
            stream_deadline = time.monotonic() + effective_timeout
            try:
                for line in response:
                    now = time.monotonic()
                    if now > stream_deadline:
                        raise InferenceClientError(
                            "Inference stream exceeded the idle deadline"
                        )
                    stream_deadline = now + effective_timeout
                    total_bytes += len(line)
                    if total_bytes > MAX_RESPONSE_BYTES:
                        raise InferenceClientError(
                            "Inference stream exceeded the response size limit"
                        )
                    if not line.startswith(b"data:"):
                        continue
                    data = line[5:].strip()
                    if not data:
                        continue
                    if data == b"[DONE]":
                        return
                    try:
                        event = json.loads(data)
                    except json.JSONDecodeError as exc:
                        raise InferenceClientError(
                            "Inference endpoint returned invalid SSE JSON"
                        ) from exc
                    if isinstance(event, dict):
                        stream_error = event.get("error")
                        if isinstance(stream_error, dict):
                            raise InferenceClientError(
                                str(
                                    stream_error.get("message")
                                    or "Inference stream failed"
                                ),
                                request_id=(
                                    str(stream_error["request_id"])
                                    if stream_error.get("request_id")
                                    else None
                                ),
                                retryable=False,
                                error_code=(
                                    str(stream_error["code"])
                                    if stream_error.get("code")
                                    else None
                                ),
                            )
                        yield event
            except (URLError, OSError, TimeoutError) as exc:
                # Once response headers or stream data exist, replay could
                # duplicate already admitted or partially consumed generation.
                # Once the HTTP stream is open, the gateway may already be
                # generating or have yielded partial output; never replay it.
                raise InferenceClientError(
                    f"Could not reach inference endpoint: {exc}",
                    retryable=False,
                ) from exc

    def embeddings(
        self,
        *,
        model: str,
        inputs: str | Sequence[str],
        timeout: float | None = None,
        **options: Any,
    ) -> dict[str, Any]:
        """Create embeddings through the same gateway and authentication contract."""
        payload: dict[str, Any] = {"model": model, "input": inputs}
        self._merge_options(payload, options)
        return self._request("POST", "embeddings", payload, timeout=timeout)

    @staticmethod
    def _merge_options(payload: dict[str, Any], options: Mapping[str, Any]) -> None:
        """Merge caller options while reserving transport-critical keys.

        ``model`` and ``stream`` describe which endpoint contract the caller
        already chose; silently letting ``options`` flip them would corrupt the
        request (an options ``stream=True`` on ``complete()`` makes the gateway
        answer with an SSE body that cannot be decoded as JSON).
        """
        for key in RESERVED_OPTION_KEYS:
            if key in options:
                raise TypeError(
                    f"'{key}' is controlled by the explicit method parameters "
                    "and cannot be overridden through options"
                )
        payload.update(options)

    def _request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        effective_timeout = timeout or self.config.timeout
        retry_deadline = time.monotonic() + self.config.retry_deadline_seconds
        for attempt in range(self.config.queue_retries + 1):
            request = Request(
                self.config.endpoint(path),
                data=body,
                headers=self.config.headers(),
                method=method,
            )
            try:
                with self._opener(request, timeout=effective_timeout) as response:
                    raw = response.read(MAX_RESPONSE_BYTES + 1)
                    request_id = response.headers.get("X-Request-ID")
            except HTTPError as exc:
                detail = exc.read(MAX_ERROR_BYTES).decode(errors="replace")
                error = self._http_error(exc, detail)
                delay = self._queue_retry_delay(error)
                # Retry if: (a) error_code is a queue rejection code, OR
                # (b) the error is marked retryable (e.g. connection failures
                # that Core classifies as retryable but have non-QUEUE codes).
                # In both cases we still respect the max-attempt and deadline limits.
                retry_now = error.error_code in QUEUE_REJECTION_CODES or error.retryable
                if (
                    not retry_now
                    or attempt >= self.config.queue_retries
                    or time.monotonic() + delay > retry_deadline
                ):
                    raise error from exc
                time.sleep(delay)
                continue
            except (URLError, OSError, TimeoutError) as exc:
                # A timeout may happen after a POST was admitted by the gateway.
                # Never replay ambiguous generation work.
                reason = getattr(exc, "reason", None)
                ambiguous_timeout = isinstance(exc, TimeoutError) or isinstance(
                    reason, TimeoutError
                )
                raise InferenceClientError(
                    f"Could not reach inference endpoint: {exc}",
                    retryable=not ambiguous_timeout,
                ) from exc
            if len(raw) > MAX_RESPONSE_BYTES:
                raise InferenceClientError(
                    "Inference response exceeded the response size limit"
                )
            try:
                result = json.loads(raw)
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise InferenceClientError(
                    "Inference endpoint returned invalid JSON"
                ) from exc
            if not isinstance(result, dict):
                raise InferenceClientError(
                    "Inference endpoint returned a non-object response"
                )
            if request_id and "request_id" not in result:
                result["request_id"] = request_id
            return result
        raise InferenceClientError("Inference queue retry budget exhausted")

    @staticmethod
    def _http_error(exc: HTTPError, detail: str) -> InferenceClientError:
        retryable = exc.code in {429, 500, 502, 503}
        request_id = exc.headers.get("X-Request-ID") if exc.headers else None
        retry_after_value = exc.headers.get("Retry-After") if exc.headers else None
        try:
            retry_after = (
                max(0.0, float(retry_after_value)) if retry_after_value else None
            )
        except (TypeError, ValueError):
            retry_after = None
        error_code = None
        message = detail
        try:
            decoded = json.loads(detail)
            if isinstance(decoded, dict):
                # Gateways disagree on the error envelope: the OpenAI
                # compatible shape is {"error": {...}} while FastAPI's default
                # is {"detail": ...}. Accept both so queue-admission retries
                # keep working against either backend (0.18.1).
                payload = decoded.get("detail")
                if not isinstance(payload, dict):
                    payload = decoded.get("error")
                if not isinstance(payload, dict):
                    payload = decoded
                if isinstance(payload, dict):
                    error_code = payload.get("code")
                    message = str(payload.get("message") or detail)
                    if exc.code in {408, 504}:
                        retryable = False
                    elif error_code in QUEUE_REJECTION_CODES:
                        retryable = True
                    else:
                        retryable = bool(payload.get("retryable", retryable))
        except (TypeError, ValueError):
            pass
        return InferenceClientError(
            f"Inference endpoint returned HTTP {exc.code}: {message}",
            status_code=exc.code,
            request_id=request_id,
            retryable=retryable,
            error_code=error_code,
            retry_after=retry_after,
        )
