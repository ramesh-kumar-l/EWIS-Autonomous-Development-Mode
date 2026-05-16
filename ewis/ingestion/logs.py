"""Log entry ingester.

Handles both structured JSON logs (e.g., structlog, logfmt) and unstructured
text logs (syslog, plain application logs). Attempts JSON parsing first; falls
back to regex-based field extraction for unstructured content.

Accepted sources: any path ending in ".log" or ".txt", "syslog", "journal",
"stdout", "stderr", or any source containing "log" in its name.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

from ewis.core.logging import get_logger
from ewis.core.types import ActivityType
from ewis.ingestion.base import BaseIngester

_log = get_logger(__name__)

_LOG_SOURCES = frozenset({"syslog", "journal", "journald", "stdout", "stderr", "application"})

# ISO-8601 / RFC-3339 timestamp scanner for unstructured logs
_ISO_TIMESTAMP_RE = re.compile(
    r"(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)"
)
# Common log level labels
_LEVEL_RE = re.compile(
    r"\b(DEBUG|INFO|WARNING|WARN|ERROR|CRITICAL|FATAL|TRACE|NOTICE)\b",
    re.IGNORECASE,
)
# JSON log field aliases (across structlog, loguru, stdlib, logfmt, GCP, etc.)
_TS_FIELDS = ("timestamp", "time", "@timestamp", "ts", "eventTime", "datetime")
_LEVEL_FIELDS = ("level", "severity", "levelname", "log_level", "loglevel")
_MSG_FIELDS = ("msg", "message", "MESSAGE", "text", "body", "event")
_LOGGER_FIELDS = ("logger", "name", "logger_name", "module")

_LEVEL_NORMALISE = {"WARN": "WARNING", "FATAL": "CRITICAL", "NOTICE": "INFO", "TRACE": "DEBUG"}

_ISO_FORMATS = (
    "%Y-%m-%dT%H:%M:%S.%fZ",
    "%Y-%m-%dT%H:%M:%SZ",
    "%Y-%m-%dT%H:%M:%S.%f%z",
    "%Y-%m-%dT%H:%M:%S%z",
    "%Y-%m-%d %H:%M:%S.%f",
    "%Y-%m-%d %H:%M:%S",
)


class LogIngester(BaseIngester):
    """Ingest log entries from structured JSON or unstructured text sources."""

    @property
    def activity_type(self) -> ActivityType:
        return ActivityType.LOG_ENTRY

    def can_handle(self, source: str) -> bool:
        lower = source.lower()
        return (
            lower in _LOG_SOURCES
            or lower.endswith(".log")
            or lower.endswith(".txt")
            or "log" in lower
        )

    # ------------------------------------------------------------------
    # BaseIngester hooks
    # ------------------------------------------------------------------

    def _parse_metadata(self, source: str, content: str, **kwargs: Any) -> dict[str, Any]:
        meta: dict[str, Any] = {"source_file": source}

        # Attempt structured JSON parsing first
        parsed = _try_json(content)
        if parsed is not None:
            meta["structured"] = True
            meta["log_level"] = _normalise_level(_first(parsed, _LEVEL_FIELDS))
            meta["logger_name"] = _first(parsed, _LOGGER_FIELDS)
            meta["message"] = _first(parsed, _MSG_FIELDS)
            meta["has_timestamp"] = any(f in parsed for f in _TS_FIELDS)
            return meta

        # Unstructured text fallback
        meta["structured"] = False
        m = _LEVEL_RE.search(content)
        if m:
            meta["log_level"] = _normalise_level(m.group(1))
        meta["line_count"] = content.count("\n") + 1
        return meta

    def _extract_timestamp(self, content: str, **kwargs: Any) -> datetime | None:
        if ts := super()._extract_timestamp(content, **kwargs):
            return ts
        # Structured JSON
        parsed = _try_json(content)
        if parsed is not None:
            raw_ts = _first(parsed, _TS_FIELDS)
            if raw_ts:
                return _parse_iso(str(raw_ts))
        # Regex scan on raw text
        m = _ISO_TIMESTAMP_RE.search(content)
        if m:
            return _parse_iso(m.group(1))
        return None


# ------------------------------------------------------------------
# Module helpers
# ------------------------------------------------------------------

def _try_json(content: str) -> dict[str, Any] | None:
    """Return parsed dict if content is valid JSON object, else None."""
    stripped = content.strip()
    if not stripped.startswith("{"):
        return None
    try:
        parsed = json.loads(stripped)
        return parsed if isinstance(parsed, dict) else None
    except (json.JSONDecodeError, ValueError):
        return None


def _first(d: dict[str, Any], keys: tuple[str, ...]) -> str:
    """Return the first non-empty string value found among the given keys."""
    for k in keys:
        v = d.get(k)
        if v is not None:
            return str(v)
    return ""


def _normalise_level(raw: str) -> str:
    upper = raw.upper() if raw else ""
    return _LEVEL_NORMALISE.get(upper, upper) if upper else "UNKNOWN"


def _parse_iso(raw: str) -> datetime | None:
    for fmt in _ISO_FORMATS:
        try:
            dt = datetime.strptime(raw, fmt)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None
