"""Provider-neutral model contracts and normalization helpers.

The core package contains provider-neutral data structures and normalization
helpers plus a shared, dependency-free client for the Jarvis inference gateway.
Provider SDKs, vendor-specific transports, credential lifecycle, and
application-specific retry/cancellation policy remain outside Core.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class ModelRequest:
    """Provider-independent model invocation request."""

    messages: Sequence[dict[str, Any]]
    tools: Sequence[dict[str, Any]] = ()
    max_output_tokens: int = 4096
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ModelUsage:
    """Normalized usage information returned by a provider."""

    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    estimated_cost: float | None = None
    cached_tokens: int = 0
    reasoning_tokens: int = 0


@dataclass(frozen=True)
class ToolCall:
    """Provider-independent tool call."""

    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class ModelResponse:
    """Provider-independent model response."""

    content: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    usage: ModelUsage = field(default_factory=ModelUsage)
    provider: str = ""
    model: str = ""
    raw: Any = None


class ModelProvider(Protocol):
    """Minimal interface implemented by every model backend."""

    provider: str
    model: str

    def complete(self, request: ModelRequest) -> ModelResponse: ...

    @property
    def last_usage(self) -> ModelUsage: ...


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value or default)
    except (TypeError, ValueError):
        return default


def normalize_usage(value: Mapping[str, Any] | None) -> ModelUsage:
    """Normalize common provider usage mappings without importing an SDK.

    Accepts the OpenAI spellings (``prompt_tokens``/``completion_tokens``)
    and the canonical input/output spellings, including nested
    ``prompt_tokens_details.cached_tokens`` and
    ``completion_tokens_details.reasoning_tokens`` counters (the same
    extraction Forge's local normalizer performed). Non-numeric values
    coerce to 0 rather than raising.
    """

    value = value or {}
    input_tokens = _safe_int(value.get("input_tokens", value.get("prompt_tokens", 0)))
    output_tokens = _safe_int(
        value.get("output_tokens", value.get("completion_tokens", 0))
    )
    total_tokens = _safe_int(
        value.get("total_tokens", input_tokens + output_tokens)
    ) or (input_tokens + output_tokens)
    cached_tokens = _safe_int(
        value.get("cached_tokens", value.get("cached_input_tokens", 0))
    )
    prompt_details = value.get("prompt_tokens_details")
    if isinstance(prompt_details, Mapping):
        cached_tokens = cached_tokens or _safe_int(
            prompt_details.get("cached_tokens", 0)
        )
    reasoning_tokens = _safe_int(value.get("reasoning_tokens", 0))
    completion_details = value.get("completion_tokens_details")
    if isinstance(completion_details, Mapping):
        reasoning_tokens = reasoning_tokens or _safe_int(
            completion_details.get("reasoning_tokens", 0)
        )
    estimated_cost = value.get("estimated_cost")
    if estimated_cost is not None:
        try:
            estimated_cost = float(estimated_cost)
        except (TypeError, ValueError):
            estimated_cost = None
    return ModelUsage(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
        estimated_cost=estimated_cost,
        cached_tokens=cached_tokens,
        reasoning_tokens=reasoning_tokens,
    )


def normalize_tool_call(
    value: Mapping[str, Any],
    *,
    default_id: str = "tool-call",
) -> ToolCall:
    """Normalize a provider-neutral tool-call mapping."""

    function = value.get("function")
    if isinstance(function, Mapping):
        name = str(function.get("name") or "")
        arguments = function.get("arguments") or {}
    else:
        name = str(value.get("name") or "")
        arguments = value.get("arguments") or {}
    if isinstance(arguments, str):
        # OpenAI's wire format ships arguments as a JSON object string, not
        # a mapping; decode it here so every consumer sees a mapping.
        try:
            decoded: Any = json.loads(arguments) if arguments else {}
        except json.JSONDecodeError as exc:
            raise TypeError("tool call arguments string is not valid JSON") from exc
        # Local OpenAI-compatible runtimes legitimately emit the JSON literal
        # "null" for a call with no arguments; treat it as an empty mapping
        # instead of discarding the provider's tool call (0.18.1).
        if decoded is None:
            decoded = {}
        arguments = decoded
    if not isinstance(arguments, Mapping):
        raise TypeError("tool call arguments must be a mapping")
    if not name:
        raise ValueError("tool call name is required")
    return ToolCall(
        id=str(value.get("id") or default_id),
        name=name,
        arguments=dict(arguments),
    )


def normalize_tool_calls(
    values: Sequence[Mapping[str, Any]] | None,
) -> tuple[ToolCall, ...]:
    """Normalize a sequence of provider tool-call mappings."""

    return tuple(
        normalize_tool_call(value, default_id=f"tool-call-{index}")
        for index, value in enumerate(values or (), start=1)
    )


def make_model_response(
    *,
    content: str = "",
    tool_calls: Sequence[ToolCall] = (),
    usage: ModelUsage | Mapping[str, Any] | None = None,
    provider: str = "",
    model: str = "",
    raw: Any = None,
) -> ModelResponse:
    """Build the canonical response while accepting raw usage mappings."""

    normalized_usage = (
        usage if isinstance(usage, ModelUsage) else normalize_usage(usage)
    )
    return ModelResponse(
        content=str(content or ""),
        tool_calls=tuple(tool_calls),
        usage=normalized_usage,
        provider=provider,
        model=model,
        raw=raw,
    )
