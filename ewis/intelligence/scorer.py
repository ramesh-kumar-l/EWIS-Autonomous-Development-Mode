"""Extraction confidence scoring for the EWIS intelligence layer.

Scores reflect how reliable and complete an extracted workflow is.
Four dimensions are evaluated independently and combined into a single
float in [0.0, 1.0] which is then mapped to a ConfidenceLevel.
"""

from __future__ import annotations

from datetime import timezone
from typing import TYPE_CHECKING

from ewis.core.logging import get_logger
from ewis.core.types import ConfidenceLevel

if TYPE_CHECKING:
    from datetime import datetime
    from ewis.core.types import Workflow, WorkflowStep

_log = get_logger(__name__)

_STEP_COUNT_WEIGHT: float = 0.35
_DIVERSITY_WEIGHT: float = 0.20
_CONTENT_QUALITY_WEIGHT: float = 0.25
_TEMPORAL_WEIGHT: float = 0.20

# Ordered high → low so first match wins
_CONFIDENCE_THRESHOLDS: list[tuple[float, ConfidenceLevel]] = [
    (0.85, ConfidenceLevel.CERTAIN),
    (0.65, ConfidenceLevel.HIGH),
    (0.45, ConfidenceLevel.MEDIUM),
    (0.0, ConfidenceLevel.LOW),
]

_ONE_HOUR_S: float = 3_600.0
_ONE_DAY_S: float = 86_400.0
_ONE_WEEK_S: float = 604_800.0


class ExtractionScorer:
    """Compute extraction confidence scores for Workflow objects.

    Thread-safe: no mutable state after construction.
    """

    def score(self, workflow: Workflow) -> float:
        """Return a confidence score in [0.0, 1.0] for this workflow.

        A score of 0.0 is returned for empty workflows. The score
        reflects step count, step diversity, content quality, and
        temporal consistency.
        """
        steps = workflow.steps
        if not steps:
            _log.debug("workflow_empty_steps", workflow_id=str(workflow.id))
            return 0.0

        step_count = self._step_count_score(len(steps))
        diversity = self._diversity_score(steps)
        quality = self._content_quality_score(steps)
        temporal = self._temporal_consistency_score(steps)

        raw = (
            step_count * _STEP_COUNT_WEIGHT
            + diversity * _DIVERSITY_WEIGHT
            + quality * _CONTENT_QUALITY_WEIGHT
            + temporal * _TEMPORAL_WEIGHT
        )
        result = min(max(raw, 0.0), 1.0)

        _log.debug(
            "workflow_scored",
            workflow_id=str(workflow.id),
            step_count_score=round(step_count, 3),
            diversity_score=round(diversity, 3),
            quality_score=round(quality, 3),
            temporal_score=round(temporal, 3),
            final_score=round(result, 3),
        )
        return result

    def score_to_confidence(self, score: float) -> ConfidenceLevel:
        """Map a numeric score to the appropriate ConfidenceLevel."""
        for threshold, level in _CONFIDENCE_THRESHOLDS:
            if score >= threshold:
                return level
        return ConfidenceLevel.LOW

    # ------------------------------------------------------------------
    # Dimension scorers (each returns a value in [0.0, 1.0])
    # ------------------------------------------------------------------

    def _step_count_score(self, count: int) -> float:
        if count == 0:
            return 0.0
        if count == 1:
            return 0.30
        if count == 2:
            return 0.50
        if count <= 5:
            return 0.70
        if count <= 10:
            return 0.85
        return 0.95

    def _diversity_score(self, steps: list[WorkflowStep]) -> float:
        if not steps:
            return 0.0
        distinct_types = len({s.activity_type for s in steps})
        # 1 type → 0.33, 2 types → 0.67, 3+ types → 1.0
        return min(distinct_types / 3.0, 1.0)

    def _content_quality_score(self, steps: list[WorkflowStep]) -> float:
        if not steps:
            return 0.0
        has_content = all(s.content.strip() for s in steps)
        has_intent = all(s.intent.strip() for s in steps)
        avg_len = sum(len(s.content) for s in steps) / len(steps)

        raw = 0.0
        if has_content:
            raw += 0.40
        if has_intent:
            raw += 0.40
        if avg_len >= 10:
            raw += 0.20
        return min(raw, 1.0)

    def _temporal_consistency_score(self, steps: list[WorkflowStep]) -> float:
        if len(steps) < 2:
            return 1.0
        aware = [_ensure_utc(s.timestamp) for s in steps]
        span_s = (max(aware) - min(aware)).total_seconds()
        if span_s <= _ONE_HOUR_S:
            return 1.0
        if span_s <= _ONE_DAY_S:
            return 0.80
        if span_s <= _ONE_WEEK_S:
            return 0.60
        return 0.40


def _ensure_utc(ts: datetime) -> datetime:
    return ts if ts.tzinfo is not None else ts.replace(tzinfo=timezone.utc)
