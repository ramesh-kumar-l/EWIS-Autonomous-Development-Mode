"""Hybrid ranking engine for EWIS workflow retrieval.

HybridRankingEngine implements the exact scoring formula from
memory-bank/ranking-engine.md:

    final_score = (
        base_score
        * confidence_multiplier[workflow.confidence]
        * exp(-0.023 * days_old)
        + min(log1p(usage_count) * 0.05, 0.15)
    )

where:
    base_score = vector_score * vector_weight + keyword_score * keyword_weight

Confidence multipliers: CERTAIN=1.00, HIGH=0.90, MEDIUM=0.75, LOW=0.55.
Recency half-life ≈ 30 days (0 days → 1.0, 30 days → 0.50, 60 days → 0.25).
Usage boost is capped at 0.15 to prevent abuse.

The engine is stateless — identical inputs always produce identical outputs.
It never modifies any workflow (Rule 8).
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field

from ewis.core.interfaces import IRankingEngine
from ewis.core.logging import get_logger
from ewis.core.types import ConfidenceLevel

if TYPE_CHECKING:
    from ewis.core.types import OperationalContext, SearchQuery, Workflow

_log = get_logger(__name__)

_CONFIDENCE_MULTIPLIERS: dict[ConfidenceLevel, float] = {
    ConfidenceLevel.CERTAIN: 1.00,
    ConfidenceLevel.HIGH: 0.90,
    ConfidenceLevel.MEDIUM: 0.75,
    ConfidenceLevel.LOW: 0.55,
}

_RECENCY_DECAY: float = 0.023
_USAGE_SCALE: float = 0.05
_USAGE_CAP: float = 0.15


class RetrievalConfig(BaseModel):
    """Retrieval weights and scoring thresholds.

    Shared between RetrievalEngine and HybridRankingEngine to ensure
    weight adjustments are applied consistently.
    """

    model_config = {"frozen": True}

    vector_weight: float = Field(default=0.7, ge=0.0, le=1.0)
    keyword_weight: float = Field(default=0.3, ge=0.0, le=1.0)
    min_score_threshold: float = Field(default=0.3, ge=0.0, le=1.0)
    use_vector_search: bool = True
    use_keyword_search: bool = True


class HybridRankingEngine(IRankingEngine):
    """Stateless hybrid ranking engine implementing the EWIS scoring formula.

    Parameters
    ----------
    config:
        Controls vector/keyword weight allocation and which search modes are
        active. Defaults to ``RetrievalConfig()`` (0.7/0.3 split, both on).
    """

    def __init__(self, config: RetrievalConfig | None = None) -> None:
        self._config = config or RetrievalConfig()

    # ------------------------------------------------------------------
    # IRankingEngine
    # ------------------------------------------------------------------

    def score(
        self,
        query: SearchQuery,
        workflow: Workflow,
        vector_score: float,
        keyword_score: float,
        context: OperationalContext | None = None,
    ) -> float:
        """Compute the final composite score for a workflow.

        Returns a float in approximately [0.0, 1.15]. Scores above 1.0 are
        possible when usage boost applies to a certain-confidence, brand-new
        workflow. Scores are deterministic for the same inputs.
        """
        cfg = self._config

        # Effective weight allocation (retrieval-rules.md Rule 5)
        if cfg.use_vector_search and cfg.use_keyword_search:
            vec_w, kw_w = cfg.vector_weight, cfg.keyword_weight
        elif cfg.use_vector_search:
            vec_w, kw_w = 1.0, 0.0
        elif cfg.use_keyword_search:
            vec_w, kw_w = 0.0, 1.0
        else:
            return 0.0

        base = vector_score * vec_w + keyword_score * kw_w
        conf_mult = _CONFIDENCE_MULTIPLIERS[workflow.confidence]
        days = _days_old(workflow.updated_at)
        recency = math.exp(-_RECENCY_DECAY * days)
        usage_count = int(workflow.metadata.get("usage_count", 0))
        usage_boost = min(math.log1p(usage_count) * _USAGE_SCALE, _USAGE_CAP)

        final = base * conf_mult * recency + usage_boost

        _log.debug(
            "workflow_ranked",
            workflow_id=str(workflow.id),
            base=round(base, 4),
            conf_mult=conf_mult,
            recency=round(recency, 4),
            usage_boost=round(usage_boost, 4),
            final=round(final, 4),
        )
        return final

    def explain(
        self,
        query: SearchQuery,
        workflow: Workflow,
        final_score: float,
        matched_terms: list[str],
    ) -> str:
        """Generate a human-readable explanation for a retrieval result."""
        days = _days_old(workflow.updated_at)
        terms_str = ", ".join(matched_terms) if matched_terms else "none"
        return (
            f"Matched '{workflow.name}' with {workflow.confidence.value} confidence "
            f"(score: {final_score:.2f}). "
            f"Relevant terms: {terms_str}. "
            f"Workflow was last updated {days} days ago."
        )


def _days_old(updated_at: datetime) -> int:
    """Return integer days between updated_at and now (UTC). Minimum 0."""
    now = datetime.now(tz=timezone.utc)
    if updated_at.tzinfo is None:
        updated_at = updated_at.replace(tzinfo=timezone.utc)
    delta = now - updated_at
    return max(delta.days, 0)
