"""Span-based tracing for EWIS observability.

Provides lightweight, local-only distributed tracing via Tracer and Span.
No external dependencies (no OpenTelemetry, no Jaeger). All spans are stored
in memory and never transmitted. Use Tracer.snapshot() to read completed spans.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import TracebackType
from typing import Any

from ewis.core.logging import get_logger

_log = get_logger(__name__)


@dataclass
class _SpanRecord:
    """Internal immutable record of a completed span."""

    name: str
    start_time: datetime
    end_time: datetime
    duration_ms: int
    tags: dict[str, str]
    status: str
    error: str | None


class Span:
    """Context manager wrapping a single traced operation.

    Created via Tracer.start_span(). Records wall-clock duration in
    milliseconds using a monotonic clock for accuracy. Tags can be added
    before or during the span. Errors are captured automatically if an
    exception propagates through the context manager (the exception itself
    is never suppressed).

    Example::

        with tracer.start_span("retrieval.pipeline", tags={"workspace": "api"}) as span:
            span.set_tag("query_length", str(len(query)))
            result = engine.search(query)
    """

    def __init__(
        self,
        name: str,
        tracer: Tracer,
        tags: dict[str, str] | None = None,
    ) -> None:
        self.name = name
        self._tracer = tracer
        self._tags: dict[str, str] = dict(tags) if tags else {}
        self._status = "ok"
        self._error: str | None = None
        self._start_time: datetime = datetime.now(timezone.utc)
        self._start_ns: int = time.perf_counter_ns()
        self._end_time: datetime | None = None
        self._duration_ms: int | None = None

    def __enter__(self) -> Span:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> bool:
        end_ns = time.perf_counter_ns()
        self._end_time = datetime.now(timezone.utc)
        self._duration_ms = max(0, (end_ns - self._start_ns) // 1_000_000)
        if exc_val is not None and self._status != "error":
            self._status = "error"
            self._error = str(exc_val)
        self._tracer._record(self)
        _log.debug(
            "span_complete",
            name=self.name,
            duration_ms=self._duration_ms,
            status=self._status,
        )
        return False

    def set_tag(self, key: str, value: str) -> None:
        """Add or overwrite a tag on this span."""
        self._tags[key] = value

    def set_error(self, error: Exception) -> None:
        """Mark the span as errored without raising. Use for handled errors."""
        self._status = "error"
        self._error = str(error)

    def to_dict(self) -> dict[str, Any]:
        """Serialize span state to a plain dict (may include None fields if not yet exited)."""
        return {
            "name": self.name,
            "start_time": self._start_time.isoformat(),
            "end_time": self._end_time.isoformat() if self._end_time else None,
            "duration_ms": self._duration_ms,
            "tags": dict(self._tags),
            "status": self._status,
            "error": self._error,
        }


class Tracer:
    """Local, thread-safe, in-memory span store.

    All spans recorded by this tracer are held in memory. No data is
    transmitted to any external system. Intended as a drop-in observability
    backend for development, testing, and embedded deployments.

    Example::

        tracer = Tracer()
        with tracer.start_span("ingest.terminal") as span:
            span.set_tag("source", "bash")
            ...
        spans = tracer.snapshot()
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._spans: list[_SpanRecord] = []

    def start_span(self, name: str, tags: dict[str, str] | None = None) -> Span:
        """Create and return a new Span. Always use as a context manager."""
        return Span(name=name, tracer=self, tags=tags)

    def _record(self, span: Span) -> None:
        """Called by Span.__exit__ to persist the completed span record."""
        record = _SpanRecord(
            name=span.name,
            start_time=span._start_time,
            end_time=span._end_time or datetime.now(timezone.utc),
            duration_ms=span._duration_ms or 0,
            tags=dict(span._tags),
            status=span._status,
            error=span._error,
        )
        with self._lock:
            self._spans.append(record)

    def snapshot(self) -> list[dict[str, Any]]:
        """Return a copy of all completed spans as a list of plain dicts.

        Each dict contains: name, start_time (ISO), end_time (ISO),
        duration_ms, tags, status ("ok"|"error"), error (str or None).
        Modifying the returned list does not affect internal state.
        """
        with self._lock:
            records = list(self._spans)
        return [
            {
                "name": r.name,
                "start_time": r.start_time.isoformat(),
                "end_time": r.end_time.isoformat(),
                "duration_ms": r.duration_ms,
                "tags": dict(r.tags),
                "status": r.status,
                "error": r.error,
            }
            for r in records
        ]

    def clear(self) -> None:
        """Remove all stored spans. Useful for test isolation."""
        with self._lock:
            self._spans.clear()

    def count(self) -> int:
        """Return the number of completed spans stored."""
        with self._lock:
            return len(self._spans)
