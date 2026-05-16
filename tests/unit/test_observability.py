"""Tests for ewis.observability — InMemoryMetricsCollector and Tracer/Span."""

from __future__ import annotations

import threading
import time

import pytest

from ewis.core.interfaces import IMetricsCollector
from ewis.observability import InMemoryMetricsCollector, Span, Tracer
from ewis.observability.tracing import Tracer as DirectTracer


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_collector() -> InMemoryMetricsCollector:
    return InMemoryMetricsCollector()


def _make_tracer() -> Tracer:
    return Tracer()


# ---------------------------------------------------------------------------
# InMemoryMetricsCollector
# ---------------------------------------------------------------------------


class TestInMemoryMetricsCollector:
    """Comprehensive tests for InMemoryMetricsCollector."""

    @pytest.fixture
    def col(self) -> InMemoryMetricsCollector:
        return _make_collector()

    # --- interface compliance ---

    def test_implements_interface(self, col: InMemoryMetricsCollector) -> None:
        assert isinstance(col, IMetricsCollector)

    # --- increment ---

    def test_increment_default_value(self, col: InMemoryMetricsCollector) -> None:
        col.increment("hits")
        assert col.snapshot()["counters"]["hits"] == 1

    def test_increment_custom_value(self, col: InMemoryMetricsCollector) -> None:
        col.increment("hits", value=5)
        assert col.snapshot()["counters"]["hits"] == 5

    def test_increment_accumulates(self, col: InMemoryMetricsCollector) -> None:
        col.increment("hits")
        col.increment("hits")
        col.increment("hits", value=3)
        assert col.snapshot()["counters"]["hits"] == 5

    def test_increment_multiple_metrics_are_independent(self, col: InMemoryMetricsCollector) -> None:
        col.increment("a", value=10)
        col.increment("b", value=20)
        snap = col.snapshot()["counters"]
        assert snap["a"] == 10
        assert snap["b"] == 20

    def test_increment_with_tags(self, col: InMemoryMetricsCollector) -> None:
        col.increment("req", tags={"env": "prod"})
        snap = col.snapshot()["counters"]
        assert "req{env=prod}" in snap
        assert snap["req{env=prod}"] == 1

    def test_increment_same_metric_different_tags_are_independent(
        self, col: InMemoryMetricsCollector
    ) -> None:
        col.increment("req", tags={"env": "prod"})
        col.increment("req", tags={"env": "dev"})
        snap = col.snapshot()["counters"]
        assert snap["req{env=prod}"] == 1
        assert snap["req{env=dev}"] == 1

    def test_increment_zero_value(self, col: InMemoryMetricsCollector) -> None:
        col.increment("x", value=0)
        assert col.snapshot()["counters"]["x"] == 0

    def test_untagged_and_tagged_same_metric_are_separate(
        self, col: InMemoryMetricsCollector
    ) -> None:
        col.increment("req")
        col.increment("req", tags={"env": "prod"})
        snap = col.snapshot()["counters"]
        assert snap["req"] == 1
        assert snap["req{env=prod}"] == 1

    # --- timing ---

    def test_timing_records_value(self, col: InMemoryMetricsCollector) -> None:
        col.timing("latency", 42)
        snap = col.snapshot()["timings"]["latency"]
        assert snap["count"] == 1
        assert snap["values"] == [42]

    def test_timing_appends_multiple_values(self, col: InMemoryMetricsCollector) -> None:
        for ms in [10, 20, 30]:
            col.timing("latency", ms)
        snap = col.snapshot()["timings"]["latency"]
        assert snap["count"] == 3
        assert snap["values"] == [10, 20, 30]

    def test_timing_with_tags(self, col: InMemoryMetricsCollector) -> None:
        col.timing("latency", 99, tags={"op": "search"})
        snap = col.snapshot()["timings"]
        assert "latency{op=search}" in snap
        assert snap["latency{op=search}"]["values"] == [99]

    def test_timing_zero_duration(self, col: InMemoryMetricsCollector) -> None:
        col.timing("latency", 0)
        snap = col.snapshot()["timings"]["latency"]
        assert snap["values"] == [0]
        assert snap["min_ms"] == 0

    # --- timing statistics ---

    def test_snapshot_timing_total_ms(self, col: InMemoryMetricsCollector) -> None:
        col.timing("t", 10)
        col.timing("t", 20)
        col.timing("t", 30)
        assert col.snapshot()["timings"]["t"]["total_ms"] == 60

    def test_snapshot_timing_mean_ms(self, col: InMemoryMetricsCollector) -> None:
        col.timing("t", 10)
        col.timing("t", 20)
        col.timing("t", 30)
        assert col.snapshot()["timings"]["t"]["mean_ms"] == pytest.approx(20.0)

    def test_snapshot_timing_min_ms(self, col: InMemoryMetricsCollector) -> None:
        col.timing("t", 10)
        col.timing("t", 50)
        assert col.snapshot()["timings"]["t"]["min_ms"] == 10

    def test_snapshot_timing_max_ms(self, col: InMemoryMetricsCollector) -> None:
        col.timing("t", 10)
        col.timing("t", 50)
        assert col.snapshot()["timings"]["t"]["max_ms"] == 50

    def test_snapshot_timing_count(self, col: InMemoryMetricsCollector) -> None:
        col.timing("t", 1)
        col.timing("t", 2)
        assert col.snapshot()["timings"]["t"]["count"] == 2

    # --- gauge ---

    def test_gauge_records_value(self, col: InMemoryMetricsCollector) -> None:
        col.gauge("queue_size", 7.0)
        assert col.snapshot()["gauges"]["queue_size"] == pytest.approx(7.0)

    def test_gauge_overwrites_previous_value(self, col: InMemoryMetricsCollector) -> None:
        col.gauge("queue_size", 7.0)
        col.gauge("queue_size", 3.14)
        assert col.snapshot()["gauges"]["queue_size"] == pytest.approx(3.14)

    def test_gauge_float_precision(self, col: InMemoryMetricsCollector) -> None:
        col.gauge("ratio", 0.123456789)
        assert col.snapshot()["gauges"]["ratio"] == pytest.approx(0.123456789)

    def test_gauge_negative_value(self, col: InMemoryMetricsCollector) -> None:
        col.gauge("delta", -5.5)
        assert col.snapshot()["gauges"]["delta"] == pytest.approx(-5.5)

    def test_gauge_with_tags(self, col: InMemoryMetricsCollector) -> None:
        col.gauge("cpu", 0.85, tags={"host": "node1"})
        snap = col.snapshot()["gauges"]
        assert "cpu{host=node1}" in snap
        assert snap["cpu{host=node1}"] == pytest.approx(0.85)

    # --- snapshot structure ---

    def test_snapshot_returns_dict(self, col: InMemoryMetricsCollector) -> None:
        assert isinstance(col.snapshot(), dict)

    def test_snapshot_has_counters_key(self, col: InMemoryMetricsCollector) -> None:
        assert "counters" in col.snapshot()

    def test_snapshot_has_timings_key(self, col: InMemoryMetricsCollector) -> None:
        assert "timings" in col.snapshot()

    def test_snapshot_has_gauges_key(self, col: InMemoryMetricsCollector) -> None:
        assert "gauges" in col.snapshot()

    def test_snapshot_empty_initially(self, col: InMemoryMetricsCollector) -> None:
        snap = col.snapshot()
        assert snap["counters"] == {}
        assert snap["timings"] == {}
        assert snap["gauges"] == {}

    def test_snapshot_is_deep_copy(self, col: InMemoryMetricsCollector) -> None:
        col.increment("x")
        snap = col.snapshot()
        snap["counters"]["x"] = 9999
        assert col.snapshot()["counters"]["x"] == 1

    def test_snapshot_timing_values_list_is_copy(self, col: InMemoryMetricsCollector) -> None:
        col.timing("t", 10)
        snap = col.snapshot()
        snap["timings"]["t"]["values"].append(9999)
        assert col.snapshot()["timings"]["t"]["values"] == [10]

    def test_snapshot_tagged_metric_key_format_multi_tag(
        self, col: InMemoryMetricsCollector
    ) -> None:
        col.increment("req", tags={"env": "prod", "region": "us"})
        snap = col.snapshot()["counters"]
        assert "req{env=prod,region=us}" in snap

    def test_snapshot_tagged_keys_are_sorted(self, col: InMemoryMetricsCollector) -> None:
        col.increment("req", tags={"z": "last", "a": "first"})
        snap = col.snapshot()["counters"]
        assert "req{a=first,z=last}" in snap

    # --- thread safety ---

    def test_thread_safe_concurrent_increments(self, col: InMemoryMetricsCollector) -> None:
        n_threads = 50
        n_per_thread = 100

        def worker() -> None:
            for _ in range(n_per_thread):
                col.increment("counter")

        threads = [threading.Thread(target=worker) for _ in range(n_threads)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert col.snapshot()["counters"]["counter"] == n_threads * n_per_thread

    def test_thread_safe_concurrent_timings(self, col: InMemoryMetricsCollector) -> None:
        n_threads = 20
        n_per_thread = 50

        def worker() -> None:
            for _ in range(n_per_thread):
                col.timing("latency", 1)

        threads = [threading.Thread(target=worker) for _ in range(n_threads)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert col.snapshot()["timings"]["latency"]["count"] == n_threads * n_per_thread

    # --- edge cases ---

    def test_unicode_metric_name(self, col: InMemoryMetricsCollector) -> None:
        col.increment("メトリクス")
        assert col.snapshot()["counters"]["メトリクス"] == 1

    def test_many_timings_statistics_accuracy(self, col: InMemoryMetricsCollector) -> None:
        values = list(range(1, 101))
        for v in values:
            col.timing("t", v)
        snap = col.snapshot()["timings"]["t"]
        assert snap["count"] == 100
        assert snap["total_ms"] == 5050
        assert snap["mean_ms"] == pytest.approx(50.5)
        assert snap["min_ms"] == 1
        assert snap["max_ms"] == 100

    def test_empty_tags_dict_same_as_none(self, col: InMemoryMetricsCollector) -> None:
        col.increment("x", tags={})
        col.increment("x", tags=None)
        assert col.snapshot()["counters"]["x"] == 2


# ---------------------------------------------------------------------------
# Tracer and Span
# ---------------------------------------------------------------------------


class TestTracer:
    """Tests for Tracer and Span."""

    @pytest.fixture
    def tracer(self) -> Tracer:
        return _make_tracer()

    # --- Span creation ---

    def test_start_span_returns_span(self, tracer: Tracer) -> None:
        span = tracer.start_span("op")
        assert isinstance(span, Span)
        # exit the span to avoid resource leak in tests
        span.__exit__(None, None, None)

    def test_span_is_context_manager(self, tracer: Tracer) -> None:
        with tracer.start_span("op") as span:
            assert isinstance(span, Span)

    def test_span_sets_name(self, tracer: Tracer) -> None:
        with tracer.start_span("my.op"):
            pass
        assert tracer.snapshot()[0]["name"] == "my.op"

    def test_span_sets_start_time(self, tracer: Tracer) -> None:
        before = time.time()
        with tracer.start_span("op"):
            pass
        snap = tracer.snapshot()[0]
        # start_time is ISO string; just check it's non-empty
        assert isinstance(snap["start_time"], str)
        assert len(snap["start_time"]) > 10

    def test_span_sets_end_time_after_exit(self, tracer: Tracer) -> None:
        with tracer.start_span("op"):
            pass
        snap = tracer.snapshot()[0]
        assert isinstance(snap["end_time"], str)
        assert len(snap["end_time"]) > 10

    def test_span_sets_duration_after_exit(self, tracer: Tracer) -> None:
        with tracer.start_span("op"):
            pass
        assert isinstance(tracer.snapshot()[0]["duration_ms"], int)

    def test_span_duration_is_nonnegative(self, tracer: Tracer) -> None:
        with tracer.start_span("op"):
            pass
        assert tracer.snapshot()[0]["duration_ms"] >= 0

    def test_span_duration_reflects_elapsed_time(self, tracer: Tracer) -> None:
        with tracer.start_span("op"):
            time.sleep(0.05)
        dur = tracer.snapshot()[0]["duration_ms"]
        assert dur >= 40  # allow some slack for slow CI

    # --- tags ---

    def test_span_default_tags_empty(self, tracer: Tracer) -> None:
        with tracer.start_span("op"):
            pass
        assert tracer.snapshot()[0]["tags"] == {}

    def test_span_tags_from_constructor(self, tracer: Tracer) -> None:
        with tracer.start_span("op", tags={"env": "test"}):
            pass
        assert tracer.snapshot()[0]["tags"]["env"] == "test"

    def test_span_set_tag(self, tracer: Tracer) -> None:
        with tracer.start_span("op") as span:
            span.set_tag("key", "value")
        assert tracer.snapshot()[0]["tags"]["key"] == "value"

    def test_span_set_tag_overwrites(self, tracer: Tracer) -> None:
        with tracer.start_span("op") as span:
            span.set_tag("env", "dev")
            span.set_tag("env", "prod")
        assert tracer.snapshot()[0]["tags"]["env"] == "prod"

    # --- status and errors ---

    def test_span_default_status_is_ok(self, tracer: Tracer) -> None:
        with tracer.start_span("op"):
            pass
        assert tracer.snapshot()[0]["status"] == "ok"

    def test_span_set_error_sets_status_error(self, tracer: Tracer) -> None:
        with tracer.start_span("op") as span:
            span.set_error(ValueError("bad"))
        assert tracer.snapshot()[0]["status"] == "error"

    def test_span_set_error_stores_message(self, tracer: Tracer) -> None:
        with tracer.start_span("op") as span:
            span.set_error(ValueError("something went wrong"))
        assert tracer.snapshot()[0]["error"] == "something went wrong"

    def test_span_ok_status_has_none_error(self, tracer: Tracer) -> None:
        with tracer.start_span("op"):
            pass
        assert tracer.snapshot()[0]["error"] is None

    def test_span_exception_sets_error_status(self, tracer: Tracer) -> None:
        with pytest.raises(RuntimeError):
            with tracer.start_span("op"):
                raise RuntimeError("boom")
        assert tracer.snapshot()[0]["status"] == "error"

    def test_span_exception_stores_error_message(self, tracer: Tracer) -> None:
        with pytest.raises(RuntimeError):
            with tracer.start_span("op"):
                raise RuntimeError("boom")
        assert tracer.snapshot()[0]["error"] == "boom"

    def test_span_exception_is_not_suppressed(self, tracer: Tracer) -> None:
        with pytest.raises(ValueError, match="propagate me"):
            with tracer.start_span("op"):
                raise ValueError("propagate me")

    def test_span_exception_span_still_recorded(self, tracer: Tracer) -> None:
        with pytest.raises(KeyError):
            with tracer.start_span("op"):
                raise KeyError("missing")
        assert tracer.count() == 1

    # --- tracer state ---

    def test_tracer_snapshot_empty_initially(self, tracer: Tracer) -> None:
        assert tracer.snapshot() == []

    def test_tracer_records_completed_span(self, tracer: Tracer) -> None:
        with tracer.start_span("op"):
            pass
        assert len(tracer.snapshot()) == 1

    def test_tracer_multiple_spans_are_all_recorded(self, tracer: Tracer) -> None:
        for name in ["a", "b", "c"]:
            with tracer.start_span(name):
                pass
        spans = tracer.snapshot()
        assert len(spans) == 3
        assert {s["name"] for s in spans} == {"a", "b", "c"}

    def test_tracer_clear_removes_all_spans(self, tracer: Tracer) -> None:
        with tracer.start_span("op"):
            pass
        tracer.clear()
        assert tracer.snapshot() == []

    def test_tracer_count(self, tracer: Tracer) -> None:
        for _ in range(5):
            with tracer.start_span("op"):
                pass
        assert tracer.count() == 5

    def test_tracer_count_zero_initially(self, tracer: Tracer) -> None:
        assert tracer.count() == 0

    def test_tracer_snapshot_is_copy(self, tracer: Tracer) -> None:
        with tracer.start_span("op"):
            pass
        snap = tracer.snapshot()
        snap.clear()
        assert tracer.count() == 1

    def test_tracer_snapshot_tags_is_copy(self, tracer: Tracer) -> None:
        with tracer.start_span("op", tags={"k": "v"}):
            pass
        snap = tracer.snapshot()
        snap[0]["tags"]["k"] = "mutated"
        assert tracer.snapshot()[0]["tags"]["k"] == "v"

    def test_tracer_snapshot_span_times_are_iso_strings(self, tracer: Tracer) -> None:
        with tracer.start_span("op"):
            pass
        snap = tracer.snapshot()[0]
        from datetime import datetime
        datetime.fromisoformat(snap["start_time"])
        datetime.fromisoformat(snap["end_time"])

    def test_span_to_dict_before_exit_has_none_fields(self, tracer: Tracer) -> None:
        span = tracer.start_span("op")
        d = span.to_dict()
        assert d["end_time"] is None
        assert d["duration_ms"] is None
        span.__exit__(None, None, None)

    # --- thread safety ---

    def test_tracer_thread_safe_concurrent_spans(self, tracer: Tracer) -> None:
        n_threads = 30

        def worker() -> None:
            with tracer.start_span("concurrent"):
                time.sleep(0.001)

        threads = [threading.Thread(target=worker) for _ in range(n_threads)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert tracer.count() == n_threads


# ---------------------------------------------------------------------------
# Shared / cross-cutting edge cases
# ---------------------------------------------------------------------------


class TestSharedEdgeCases:
    """Cross-cutting edge cases for the observability module."""

    def test_metrics_and_tracer_work_together(self) -> None:
        col = _make_collector()
        tracer = _make_tracer()
        with tracer.start_span("pipeline") as span:
            col.increment("pipeline.runs")
            col.timing("pipeline.latency_ms", 25)
            span.set_tag("stage", "retrieval")
        assert col.snapshot()["counters"]["pipeline.runs"] == 1
        assert col.snapshot()["timings"]["pipeline.latency_ms"]["count"] == 1
        assert tracer.snapshot()[0]["tags"]["stage"] == "retrieval"

    def test_module_exports_public_api(self) -> None:
        from ewis.observability import InMemoryMetricsCollector, Span, Tracer
        assert InMemoryMetricsCollector is not None
        assert Tracer is not None
        assert Span is not None

    def test_snapshot_independence_between_collectors(self) -> None:
        col1 = _make_collector()
        col2 = _make_collector()
        col1.increment("x", value=10)
        col2.increment("x", value=20)
        assert col1.snapshot()["counters"]["x"] == 10
        assert col2.snapshot()["counters"]["x"] == 20

    def test_tracer_instances_are_independent(self) -> None:
        t1 = _make_tracer()
        t2 = _make_tracer()
        with t1.start_span("only-in-t1"):
            pass
        assert t1.count() == 1
        assert t2.count() == 0

    def test_metrics_gauge_then_increment_independent_families(self) -> None:
        col = _make_collector()
        col.gauge("metric", 5.0)
        col.increment("metric")
        snap = col.snapshot()
        assert snap["gauges"]["metric"] == pytest.approx(5.0)
        assert snap["counters"]["metric"] == 1

    def test_metrics_timing_does_not_affect_counters(self) -> None:
        col = _make_collector()
        col.timing("latency", 100)
        assert "latency" not in col.snapshot()["counters"]

    def test_large_counter_value(self) -> None:
        col = _make_collector()
        col.increment("big", value=10_000_000)
        assert col.snapshot()["counters"]["big"] == 10_000_000

    def test_span_name_preserved_through_tracer(self) -> None:
        tracer = _make_tracer()
        with tracer.start_span("ewis.retrieval.search"):
            pass
        assert tracer.snapshot()[0]["name"] == "ewis.retrieval.search"
