"""Abstract base ingester with the standard ingestion pipeline.

All concrete ingesters inherit from BaseIngester and override
``_parse_metadata()`` and optionally ``_extract_timestamp()``.

Pipeline order (enforced here, not in subclasses):
    1. Validate source non-empty
    2. Enforce content size limit
    3. Apply skip-pattern filtering
    4. Delegate to subclass for metadata / timestamp
    5. Apply secret redaction (fail-safe: RedactionError propagates)
    6. Build RawActivity and persist to store
    7. Return IngestionResult with timing
"""

from __future__ import annotations

import re
import time
from abc import abstractmethod
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from ewis.config.settings import IngestionConfig
from ewis.core.errors import ContentSizeError, IngestionError
from ewis.core.interfaces import IActivityIngester, IActivityStore, ISecretRedactor
from ewis.core.logging import get_logger
from ewis.core.types import (
    ActivityType,
    IngestionResult,
    RawActivity,
    RedactionStatus,
)

_log = get_logger(__name__)


class BaseIngester(IActivityIngester):
    """Shared ingestion pipeline for all activity source types.

    Subclasses must implement:
        - ``activity_type`` property
        - ``can_handle(source)``
        - ``_parse_metadata(source, content, **kwargs)``

    Subclasses may override:
        - ``_extract_timestamp(content, **kwargs)`` — default returns None (uses utcnow)
    """

    def __init__(
        self,
        store: IActivityStore,
        redactor: ISecretRedactor | None,
        config: IngestionConfig,
        workspace: str | None = None,
    ) -> None:
        self._store = store
        self._redactor = redactor
        self._config = config
        self._workspace = workspace

    # ------------------------------------------------------------------
    # IActivityIngester — final pipeline (subclasses extend via hooks)
    # ------------------------------------------------------------------

    def ingest(self, source: str, content: str, **kwargs: Any) -> IngestionResult:
        """Execute the standard ingestion pipeline and return a result."""
        started_ms = _monotonic_ms()
        activity_id: UUID = uuid4()

        # 1. Source validation
        if not source or not source.strip():
            return _failure(activity_id, self.activity_type, "source must not be empty")

        # 2. Content size enforcement (ADR-007 / schemas.md constraint)
        content_bytes = len(content.encode("utf-8"))
        if content_bytes > self._config.max_content_bytes:
            raise ContentSizeError(
                f"Content exceeds limit of {self._config.max_content_bytes} bytes "
                f"(got {content_bytes}). Source: {source!r}"
            )

        # 3. Skip-pattern filtering
        for raw_pattern in self._config.skip_patterns:
            try:
                if re.search(raw_pattern, content, re.IGNORECASE):
                    return _failure(
                        activity_id,
                        self.activity_type,
                        f"content matched skip pattern: {raw_pattern!r}",
                    )
            except re.error:
                _log.warning("invalid_skip_pattern", pattern=raw_pattern)

        warnings: list[str] = []

        # 4. Subclass metadata + timestamp (non-fatal failures become warnings)
        try:
            metadata = self._parse_metadata(source, content, **kwargs)
        except Exception as exc:
            _log.warning("metadata_extraction_failed", source=source, error=str(exc))
            warnings.append(f"metadata extraction failed: {exc}")
            metadata = {}

        ts = self._extract_timestamp(content, **kwargs) or datetime.now(tz=timezone.utc)

        # 5. Secret redaction — RedactionError propagates (fail-safe: never store raw)
        redacted = False
        if self._config.redact_secrets and self._redactor is not None:
            content, redacted = self._redactor.redact(content)
            redaction_status = RedactionStatus.REDACTED if redacted else RedactionStatus.CLEAN
        else:
            redaction_status = RedactionStatus.CLEAN

        # 6. Resolve workspace and session from kwargs, falling back to instance default
        workspace: str | None = kwargs.get("workspace", self._workspace)
        session_id: str | None = kwargs.get("session_id")

        activity = RawActivity(
            id=activity_id,
            activity_type=self.activity_type,
            source=source,
            content=content,
            timestamp=ts,
            metadata=metadata,
            workspace=workspace,
            session_id=session_id,
            redaction_status=redaction_status,
        )

        try:
            self._store.save(activity)
        except Exception as exc:
            raise IngestionError(f"Failed to persist activity from {source!r}: {exc}") from exc

        elapsed = _monotonic_ms() - started_ms
        _log.info(
            "activity_ingested",
            activity_id=str(activity_id),
            activity_type=self.activity_type.value,
            source=source,
            workspace=workspace,
            redacted=redacted,
            processing_ms=elapsed,
        )

        return IngestionResult(
            activity_id=activity_id,
            success=True,
            activity_type=self.activity_type,
            redacted=redacted,
            warnings=warnings,
            processing_ms=elapsed,
        )

    # ------------------------------------------------------------------
    # Extension hooks
    # ------------------------------------------------------------------

    @abstractmethod
    def _parse_metadata(self, source: str, content: str, **kwargs: Any) -> dict[str, Any]:
        """Return source-specific metadata dict for the activity."""

    def _extract_timestamp(self, content: str, **kwargs: Any) -> datetime | None:
        """Return a datetime for the activity, or None to use current UTC time.

        Base implementation accepts an explicit ``timestamp`` kwarg (datetime).
        Subclasses override to parse timestamps from content.
        """
        ts = kwargs.get("timestamp")
        if isinstance(ts, datetime):
            if ts.tzinfo is None:
                return ts.replace(tzinfo=timezone.utc)
            return ts.astimezone(timezone.utc)
        return None


# ------------------------------------------------------------------
# Module-level helpers
# ------------------------------------------------------------------

def _monotonic_ms() -> int:
    return time.monotonic_ns() // 1_000_000


def _failure(activity_id: UUID, activity_type: ActivityType, error: str) -> IngestionResult:
    return IngestionResult(
        activity_id=activity_id,
        success=False,
        activity_type=activity_type,
        error=error,
    )
