"""Structured logging configuration for EWIS.

Uses structlog with JSON output (production) or ConsoleRenderer (development).
All modules should obtain loggers via get_logger(), never via the stdlib logging
module directly.
"""

from __future__ import annotations

import logging
import sys
from contextlib import contextmanager
from typing import Any, Generator, TextIO

import structlog


def setup_logging(
    level: str = "INFO",
    fmt: str = "json",
    output: TextIO | None = None,
) -> None:
    """Configure structlog for all EWIS modules.

    Args:
        level: Log level name ("DEBUG", "INFO", "WARNING", "ERROR").
        fmt: Output format — "json" (default, machine-parseable) or "console" (human-readable).
        output: Output stream. Defaults to stdout.
    """
    log_level = getattr(logging, level.upper(), logging.INFO)

    shared_processors: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.ExceptionRenderer(),
    ]

    if fmt == "console":
        renderer: Any = structlog.dev.ConsoleRenderer(colors=True)
    else:
        renderer = structlog.processors.JSONRenderer()

    structlog.configure(
        processors=[*shared_processors, renderer],
        wrapper_class=structlog.make_filtering_bound_logger(log_level),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(file=output or sys.stdout),
        cache_logger_on_first_use=True,
    )

    # Mirror to stdlib so SQLAlchemy and other libraries respect the level.
    logging.basicConfig(level=log_level, stream=output or sys.stdout)


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    """Return a structured logger bound to the given module name."""
    return structlog.get_logger(name)


@contextmanager
def log_context(**kwargs: Any) -> Generator[None, None, None]:
    """Bind key-value pairs to all log events emitted within this block.

    Example:
        with log_context(workspace="payments", session_id="abc123"):
            log.info("ingesting", source="bash")
        # event carries workspace and session_id automatically
    """
    structlog.contextvars.bind_contextvars(**kwargs)
    try:
        yield
    finally:
        structlog.contextvars.unbind_contextvars(*kwargs.keys())
