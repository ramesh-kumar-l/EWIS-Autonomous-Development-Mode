"""Retrieval engine — the full 5-step retrieval pipeline for EWIS.

RetrievalEngine orchestrates candidate selection, scoring, ranking, filtering,
and output construction according to retrieval-rules.md.

Pipeline (executed in order for every search call):
    1. Candidate Selection  — workspace, status, tag, activity-type filters
    2. Scoring              — BM25 keyword + optional vector + tag boost
    3. Ranking Adjustments  — confidence multiplier × recency + usage boost
    4. Filtering            — min_score_threshold, min_confidence
    5. Output               — sort descending, apply limit, build explanations

Rule compliance
---------------
- Rule 1  : scores below min_score_threshold are silently discarded.
- Rule 2  : result count capped at SearchQuery.limit (default 5, max 50).
- Rule 3  : workspace isolation is default; None means cross-workspace.
- Rule 4  : min_confidence filter applied after scoring.
- Rule 5  : weight allocation adjusts automatically when one index type is
            unavailable (no vector_index → full keyword weight).
- Rule 6  : ConfidenceLevel on each result is derived from its final_score.
- Rule 7  : every RetrievalResult carries explanation and matched_terms.
- Rule 8  : retrieval never modifies stored workflows.
- Rule 9  : tag filter uses AND semantics (all tags must match).
- Rule 10 : activity_type filter: at least one matching step type required.
- Rule 11 : only validated/published returned unless include_drafts=True.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from ewis.core.interfaces import IVectorIndex, IWorkflowStore
from ewis.core.logging import get_logger
from ewis.core.types import (
    ConfidenceLevel,
    RetrievalResult,
    SearchQuery,
    Workflow,
    WorkflowStatus,
)
from ewis.retrieval.index import KeywordIndex
from ewis.retrieval.ranking import HybridRankingEngine, RetrievalConfig

if TYPE_CHECKING:
    from ewis.core.types import OperationalContext

_log = get_logger(__name__)

_VALID_STATUSES: frozenset[WorkflowStatus] = frozenset(
    {WorkflowStatus.VALIDATED, WorkflowStatus.PUBLISHED}
)

_CONFIDENCE_ORDER: dict[ConfidenceLevel, int] = {
    ConfidenceLevel.LOW: 0,
    ConfidenceLevel.MEDIUM: 1,
    ConfidenceLevel.HIGH: 2,
    ConfidenceLevel.CERTAIN: 3,
}

_SCORE_TO_CONFIDENCE: list[tuple[float, ConfidenceLevel]] = [
    (0.85, ConfidenceLevel.CERTAIN),
    (0.65, ConfidenceLevel.HIGH),
    (0.45, ConfidenceLevel.MEDIUM),
    (0.30, ConfidenceLevel.LOW),
]

_TAG_BOOST_PER_TAG: float = 0.10
_MAX_TAG_BOOST: float = 0.30
_LIST_CHUNK: int = 500


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def _score_to_confidence(score: float) -> ConfidenceLevel | None:
    for threshold, level in _SCORE_TO_CONFIDENCE:
        if score >= threshold:
            return level
    return None


def _workflow_text(workflow: Workflow) -> str:
    """Build the indexable text for a workflow (matches vector embedding spec)."""
    intents = " ".join(s.intent for s in workflow.steps)
    return f"{workflow.name}. {workflow.description}. {intents}"


def _utc_ts(dt: datetime) -> float:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


class RetrievalEngine:
    """Full retrieval pipeline for EWIS workflows.

    The engine automatically disables vector search when no ``vector_index``
    is provided and allocates the full weight to keyword search instead
    (Rule 5). This ensures keyword-only deployments work correctly out of
    the box without manual config overrides.

    Parameters
    ----------
    store:
        Persistent workflow store for loading candidates.
    keyword_index:
        Always-available BM25 keyword index.
    vector_index:
        Optional vector index (e.g., FAISS). When ``None``, vector search is
        disabled and keyword_weight is promoted to 1.0.
    config:
        Retrieval configuration. If ``None``, uses defaults. When
        ``vector_index`` is ``None`` and ``config.use_vector_search=True``,
        the engine silently promotes ``use_vector_search=False`` so the
        ranking formula produces correct results.
    """

    def __init__(
        self,
        store: IWorkflowStore,
        keyword_index: KeywordIndex,
        vector_index: IVectorIndex | None = None,
        config: RetrievalConfig | None = None,
    ) -> None:
        base = config or RetrievalConfig()
        # Auto-disable vector search when no index is provided (Rule 5)
        if vector_index is None and base.use_vector_search:
            effective = base.model_copy(update={"use_vector_search": False})
        else:
            effective = base

        self._config = effective
        self._store = store
        self._keyword_index = keyword_index
        self._vector_index = vector_index
        self._ranking_engine = HybridRankingEngine(effective)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def search(
        self,
        query: SearchQuery,
        context: OperationalContext | None = None,
    ) -> list[RetrievalResult]:
        """Execute the full retrieval pipeline and return ranked results.

        Always returns at most ``query.limit`` results. Zero results is the
        correct answer when no candidate exceeds configured thresholds (Rule 1).
        All results carry human-readable explanations (Rule 7).
        """
        candidates = self._select_candidates(query)
        if not candidates:
            _log.info(
                "retrieval_no_candidates",
                query=query.query,
                workspace=query.workspace,
            )
            return []

        candidates_by_id = {str(w.id): w for w in candidates}

        _log.debug(
            "retrieval_candidates_selected",
            query=query.query,
            count=len(candidates),
        )

        scored = self._score_candidates(query, candidates)
        results = self._filter_and_rank(query, scored, candidates_by_id)

        # Tie-breaking: score DESC → confidence DESC → updated_at DESC → name ASC
        results.sort(
            key=lambda r: (
                -r.score,
                -_CONFIDENCE_ORDER[r.confidence],
                -_utc_ts(candidates_by_id[str(r.workflow_id)].updated_at),
                candidates_by_id[str(r.workflow_id)].name,
            )
        )

        final = results[: query.limit]
        _log.info(
            "retrieval_complete",
            query=query.query,
            candidates=len(candidates),
            results=len(final),
        )
        return final

    def index_workflow(self, workflow: Workflow) -> None:
        """Add or update a workflow in the keyword (and optional vector) index.

        Must be called after saving a workflow to the store to make it
        retrievable via ``search()``.
        """
        text = _workflow_text(workflow)
        wid = str(workflow.id)
        self._keyword_index.index(wid, text)
        if self._vector_index is not None:
            self._vector_index.index(wid, text)

    def remove_workflow(self, workflow_id: str) -> None:
        """Remove a workflow from all indices."""
        self._keyword_index.remove(workflow_id)
        if self._vector_index is not None:
            self._vector_index.remove(workflow_id)

    # ------------------------------------------------------------------
    # Step 1: Candidate selection
    # ------------------------------------------------------------------

    def _select_candidates(self, query: SearchQuery) -> list[Workflow]:
        """Load workflows from the store and apply pre-scoring filters."""
        workflows: list[Workflow] = []
        offset = 0
        while True:
            batch = self._store.list(
                limit=_LIST_CHUNK,
                offset=offset,
                workspace=query.workspace,
            )
            if not batch:
                break
            workflows.extend(batch)
            if len(batch) < _LIST_CHUNK:
                break
            offset += _LIST_CHUNK

        candidates: list[Workflow] = []
        for wf in workflows:
            # Rule 11: status filter
            if not query.include_drafts and wf.status not in _VALID_STATUSES:
                continue
            # Rule 9: tag filter (AND semantics — all specified tags must match)
            if query.tags and not all(t in wf.tags for t in query.tags):
                continue
            # Rule 10: activity type filter
            if query.activity_types:
                step_types = {s.activity_type for s in wf.steps}
                if not any(at in step_types for at in query.activity_types):
                    continue
            candidates.append(wf)

        return candidates

    # ------------------------------------------------------------------
    # Step 2: Scoring
    # ------------------------------------------------------------------

    def _score_candidates(
        self,
        query: SearchQuery,
        candidates: list[Workflow],
    ) -> dict[str, tuple[float, float, list[str]]]:
        """Return {workflow_id: (vector_score, keyword_score, matched_terms)}."""
        # Request all indexed scores so we can filter to our candidate set
        fetch_limit = max(self._keyword_index.count(), len(candidates)) + 1

        kw_raw: dict[str, float] = {}
        if self._config.use_keyword_search:
            kw_raw = dict(self._keyword_index.search(query.query, limit=fetch_limit))

        vec_raw: dict[str, float] = {}
        if self._vector_index is not None and self._config.use_vector_search:
            vec_raw = dict(self._vector_index.search(query.query, limit=fetch_limit))

        query_tokens = set(_tokenize(query.query))

        scored: dict[str, tuple[float, float, list[str]]] = {}
        for wf in candidates:
            wid = str(wf.id)

            # Tag boost added to keyword score (capped at 1.0)
            tag_boost = 0.0
            if query.tags:
                matching = sum(1 for t in query.tags if t in wf.tags)
                tag_boost = min(matching * _TAG_BOOST_PER_TAG, _MAX_TAG_BOOST)

            keyword_score = min(kw_raw.get(wid, 0.0) + tag_boost, 1.0)
            vector_score = vec_raw.get(wid, 0.0)

            # Matched terms: query tokens present in the workflow's indexed text
            wf_tokens = set(_tokenize(_workflow_text(wf)))
            matched_terms = sorted(query_tokens & wf_tokens)

            scored[wid] = (vector_score, keyword_score, matched_terms)

        return scored

    # ------------------------------------------------------------------
    # Steps 3 + 4: Rank and filter
    # ------------------------------------------------------------------

    def _filter_and_rank(
        self,
        query: SearchQuery,
        scored: dict[str, tuple[float, float, list[str]]],
        candidates_by_id: dict[str, Workflow],
    ) -> list[RetrievalResult]:
        results: list[RetrievalResult] = []

        for wid, (vec_score, kw_score, matched_terms) in scored.items():
            wf = candidates_by_id.get(wid)
            if wf is None:
                continue

            final_score = self._ranking_engine.score(query, wf, vec_score, kw_score)

            # Rule 1: discard below min_score_threshold
            if final_score < self._config.min_score_threshold:
                continue

            # Rule 6: derive confidence from score
            result_confidence = _score_to_confidence(final_score)
            if result_confidence is None:
                continue

            # Rule 4: min_confidence filter
            if result_confidence < query.min_confidence:
                continue

            explanation = self._ranking_engine.explain(
                query, wf, final_score, matched_terms
            )

            results.append(
                RetrievalResult(
                    workflow_id=wf.id,
                    workflow=wf,
                    score=round(final_score, 6),
                    confidence=result_confidence,
                    explanation=explanation,
                    matched_terms=matched_terms,
                )
            )

        return results
