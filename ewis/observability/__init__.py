"""Observability — metrics, tracing, and local analytics.

Public API::

    from ewis.observability import InMemoryMetricsCollector, Tracer, Span

    metrics = InMemoryMetricsCollector()
    metrics.increment("ingestion.count")
    metrics.timing("retrieval.latency_ms", 42)
    metrics.gauge("index.size", 1024.0)
    print(metrics.snapshot())

    tracer = Tracer()
    with tracer.start_span("retrieval.pipeline", tags={"workspace": "api"}) as span:
        span.set_tag("query", "deploy rollback")
        ...
    print(tracer.snapshot())

All data stays in process memory. No network calls are made.
"""

from ewis.observability.metrics import InMemoryMetricsCollector
from ewis.observability.tracing import Span, Tracer

__all__ = [
    "InMemoryMetricsCollector",
    "Span",
    "Tracer",
]
