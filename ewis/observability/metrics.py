"""In-memory metrics collector for EWIS observability.

InMemoryMetricsCollector provides a thread-safe, local-only metrics backend
suitable for development, testing, and embedded deployments. All data stays
in process memory and is never transmitted externally. Use snapshot() to
read current state at any point.
"""

from __future__ import annotations

import threading
from collections import defaultdict
from typing import Any

from ewis.core.interfaces import IMetricsCollector
from ewis.core.logging import get_logger

_log = get_logger(__name__)


def _make_tag_key(tags: dict[str, str] | None) -> frozenset[tuple[str, str]]:
    if not tags:
        return frozenset()
    return frozenset(tags.items())


def _format_metric_key(name: str, tag_key: frozenset[tuple[str, str]]) -> str:
    if not tag_key:
        return name
    pairs = ",".join(f"{k}={v}" for k, v in sorted(tag_key))
    return f"{name}{{{pairs}}}"


class InMemoryMetricsCollector(IMetricsCollector):
    """Thread-safe, in-memory metrics backend implementing IMetricsCollector.

    Stores three metric families:
    - Counters: cumulative integer sums (increment-only)
    - Timings: ordered list of duration observations with derived statistics
    - Gauges: latest point-in-time scalar value (each write overwrites)

    Tags create independent entries per unique tag combination. The metric
    key format in snapshot() is ``name`` for untagged or ``name{k=v,...}``
    for tagged metrics (keys sorted for determinism).
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: dict[tuple[str, frozenset[tuple[str, str]]], int] = defaultdict(int)
        self._timings: dict[tuple[str, frozenset[tuple[str, str]]], list[int]] = defaultdict(list)
        self._gauges: dict[tuple[str, frozenset[tuple[str, str]]], float] = {}

    def increment(self, metric: str, value: int = 1, tags: dict[str, str] | None = None) -> None:
        """Add value to a counter (default: +1). Tags create independent entries."""
        tag_key = _make_tag_key(tags)
        with self._lock:
            self._counters[(metric, tag_key)] += value
        _log.debug("metrics_increment", metric=metric, value=value)

    def timing(self, metric: str, duration_ms: int, tags: dict[str, str] | None = None) -> None:
        """Append a timing observation in milliseconds. All values are kept."""
        tag_key = _make_tag_key(tags)
        with self._lock:
            self._timings[(metric, tag_key)].append(duration_ms)
        _log.debug("metrics_timing", metric=metric, duration_ms=duration_ms)

    def gauge(self, metric: str, value: float, tags: dict[str, str] | None = None) -> None:
        """Set a gauge to the current value, overwriting the previous reading."""
        tag_key = _make_tag_key(tags)
        with self._lock:
            self._gauges[(metric, tag_key)] = value
        _log.debug("metrics_gauge", metric=metric, value=value)

    def snapshot(self) -> dict[str, Any]:
        """Return a deep copy of all current metrics.

        The returned dict has three top-level keys:
        - ``counters``: ``{metric_key: int}`` — cumulative sums
        - ``timings``: ``{metric_key: {count, total_ms, mean_ms, min_ms, max_ms, values}}``
        - ``gauges``: ``{metric_key: float}`` — latest recorded value

        Modifying the returned dict does not affect internal state.
        """
        with self._lock:
            counters_raw = dict(self._counters)
            timings_raw = {k: list(v) for k, v in self._timings.items()}
            gauges_raw = dict(self._gauges)

        counters = {
            _format_metric_key(name, tag_key): count
            for (name, tag_key), count in counters_raw.items()
        }
        timings: dict[str, Any] = {}
        for (name, tag_key), values in timings_raw.items():
            key = _format_metric_key(name, tag_key)
            timings[key] = {
                "count": len(values),
                "total_ms": sum(values),
                "mean_ms": sum(values) / len(values) if values else 0.0,
                "min_ms": min(values) if values else None,
                "max_ms": max(values) if values else None,
                "values": values,
            }
        gauges = {
            _format_metric_key(name, tag_key): value
            for (name, tag_key), value in gauges_raw.items()
        }
        return {"counters": counters, "timings": timings, "gauges": gauges}
