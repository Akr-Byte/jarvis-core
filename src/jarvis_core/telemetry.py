"""OpenTelemetry-compatible tracing with a dependency-free fallback."""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from time import perf_counter, time
from typing import Any

from ._persistence import append_jsonl_line


@dataclass
class SpanRecord:
    name: str
    trace_id: str
    span_id: str
    parent_span_id: str | None
    started_at: float
    ended_at: float | None = None
    attributes: dict[str, Any] = field(default_factory=dict)
    status: str = "ok"
    error: str | None = None

    @property
    def duration_ms(self) -> float | None:
        if self.ended_at is None:
            return None
        return max(0.0, (self.ended_at - self.started_at) * 1000.0)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "trace_id": self.trace_id,
            "span_id": self.span_id,
            "parent_span_id": self.parent_span_id,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "duration_ms": self.duration_ms,
            "status": self.status,
            "error": self.error,
            "attributes": self.attributes,
        }


class Telemetry:
    """Small tracing facade that emits JSONL and optionally native OTel spans."""

    def __init__(
        self,
        *,
        service_name: str = "jarvis",
        jsonl_path: str | Path | None = None,
    ) -> None:
        self.service_name = service_name
        self.jsonl_path = Path(jsonl_path).expanduser() if jsonl_path else None
        self.records: list[SpanRecord] = []
        self._otel_tracer = None
        try:
            from opentelemetry import trace  # type: ignore

            self._otel_tracer = trace.get_tracer(service_name)
        except Exception:  # noqa: BLE001 - telemetry is optional; never break the host app
            self._otel_tracer = None

    @contextmanager
    def span(
        self,
        name: str,
        *,
        trace_id: str | None = None,
        parent_span_id: str | None = None,
        **attributes: Any,
    ) -> Iterator[SpanRecord]:
        record = SpanRecord(
            name=name,
            trace_id=trace_id or uuid.uuid4().hex,
            span_id=uuid.uuid4().hex[:16],
            parent_span_id=parent_span_id,
            started_at=time(),
            attributes={"service.name": self.service_name, **attributes},
        )
        started = perf_counter()
        otel_cm = (
            self._otel_tracer.start_as_current_span(name) if self._otel_tracer else None
        )
        native = otel_cm.__enter__() if otel_cm else None
        if native is not None:
            for key, value in record.attributes.items():
                try:
                    native.set_attribute(key, value)
                except Exception:  # noqa: BLE001, S110 - telemetry must never break the host app
                    pass
        try:
            yield record
        except BaseException as exc:
            record.status = "error"
            record.error = str(exc)[:4000]
            if native is not None:
                try:
                    native.record_exception(exc)
                except Exception:  # noqa: BLE001, S110 - telemetry must never mask the original error
                    pass
            raise
        finally:
            elapsed = perf_counter() - started
            record.ended_at = record.started_at + elapsed
            self.records.append(record)
            self._write(record)
            if otel_cm:
                otel_cm.__exit__(None, None, None)

    def _write(self, record: SpanRecord) -> None:
        path = self.jsonl_path
        if path is None:
            configured = os.getenv("JARVIS_OTEL_JSONL")
            path = Path(configured).expanduser() if configured else None
        if path is None:
            return
        append_jsonl_line(
            path,
            json.dumps(record.to_dict(), ensure_ascii=False, default=str),
        )

    def summary(self) -> dict[str, Any]:
        durations = [item.duration_ms or 0.0 for item in self.records]
        return {
            "service": self.service_name,
            "spans": len(self.records),
            "errors": sum(item.status == "error" for item in self.records),
            "duration_ms": sum(durations),
        }


_OTEL_CONFIGURED: bool | None = None


def configure_otel(
    service_name: str = "jarvis",
    *,
    endpoint: str | None = None,
) -> bool:
    """Configure an OTLP-forwarding SDK provider when an endpoint is set.

    The endpoint comes from the argument or ``OTEL_EXPORTER_OTLP_ENDPOINT``.
    Without one this is a no-op (and a later call may still configure once an
    endpoint appears) and the dependency-free JSONL fallback remains
    available. Returns True when an SDK provider is in place (installed by
    this call, a previous call, or pre-existing), False otherwise. Safe to
    call repeatedly; the setup attempt itself happens at most once.
    """
    global _OTEL_CONFIGURED
    if _OTEL_CONFIGURED is not None:
        return _OTEL_CONFIGURED
    target = endpoint or os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "")
    if not target:
        return False
    try:
        from opentelemetry import trace  # type: ignore
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import (  # type: ignore
            OTLPSpanExporter,
        )
        from opentelemetry.sdk.resources import Resource  # type: ignore
        from opentelemetry.sdk.trace import TracerProvider  # type: ignore
        from opentelemetry.sdk.trace.export import BatchSpanProcessor  # type: ignore

        current = trace.get_tracer_provider()
        if current.__class__.__module__.startswith("opentelemetry.sdk"):
            _OTEL_CONFIGURED = True
            return True
        provider = TracerProvider(
            resource=Resource.create({"service.name": service_name})
        )
        provider.add_span_processor(
            BatchSpanProcessor(OTLPSpanExporter(endpoint=target))
        )
        trace.set_tracer_provider(provider)
    except Exception:  # noqa: BLE001 - OTel setup is optional; report unconfigured instead of raising
        _OTEL_CONFIGURED = False
        return False
    _OTEL_CONFIGURED = True
    return True
