"""Workflow deduplication for the EWIS intelligence layer.

Two deduplication strategies are applied in order on each candidate:

1. Exact dedup — SHA-256 of sorted, normalised step contents.
   If a fingerprint has already been seen, the workflow is discarded.

2. Near-dedup — Jaccard similarity of step-content token sets.
   If similarity ≥ threshold (default 0.85), the workflow is discarded
   as a near-duplicate of an already-accepted workflow.

Both strategies are deterministic and stateless; all state lives in
local variables within each call.
"""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING

from ewis.core.logging import get_logger

if TYPE_CHECKING:
    from ewis.core.types import Workflow

_log = get_logger(__name__)

_DEFAULT_JACCARD_THRESHOLD: float = 0.85


class WorkflowDeduplicator:
    """Remove duplicate and near-duplicate workflows before storage.

    Thread-safe: no mutable state after construction.
    """

    def __init__(self, jaccard_threshold: float = _DEFAULT_JACCARD_THRESHOLD) -> None:
        if not 0.0 < jaccard_threshold <= 1.0:
            raise ValueError(
                f"jaccard_threshold must be in (0.0, 1.0], got {jaccard_threshold!r}"
            )
        self._threshold = jaccard_threshold

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def deduplicate(self, workflows: list[Workflow]) -> list[Workflow]:
        """Return a deduplicated list, preserving first-seen order."""
        seen_fingerprints: set[str] = set()
        seen_token_sets: list[frozenset[str]] = []
        result: list[Workflow] = []

        for workflow in workflows:
            fp = self._fingerprint(workflow)
            if fp in seen_fingerprints:
                _log.debug(
                    "workflow_exact_duplicate",
                    workflow_id=str(workflow.id),
                    fingerprint=fp[:16],
                )
                continue

            token_set = self._token_set(workflow)
            if self._is_near_duplicate(token_set, seen_token_sets):
                _log.debug("workflow_near_duplicate", workflow_id=str(workflow.id))
                continue

            seen_fingerprints.add(fp)
            seen_token_sets.append(token_set)
            result.append(workflow)

        removed = len(workflows) - len(result)
        if removed:
            _log.info("workflows_deduplicated", removed=removed, kept=len(result))
        return result

    def is_duplicate(self, workflow: Workflow, existing: list[Workflow]) -> bool:
        """Return True if workflow is a duplicate of any workflow in existing."""
        fp = self._fingerprint(workflow)
        if fp in {self._fingerprint(w) for w in existing}:
            return True
        token_set = self._token_set(workflow)
        return self._is_near_duplicate(token_set, [self._token_set(w) for w in existing])

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _fingerprint(self, workflow: Workflow) -> str:
        parts = sorted(s.content.strip().lower() for s in workflow.steps)
        return hashlib.sha256("\n".join(parts).encode()).hexdigest()

    def _token_set(self, workflow: Workflow) -> frozenset[str]:
        tokens: set[str] = set()
        for step in workflow.steps:
            tokens.update(step.content.lower().split())
        return frozenset(tokens)

    def _jaccard(self, a: frozenset[str], b: frozenset[str]) -> float:
        if not a and not b:
            return 1.0
        union = len(a | b)
        return len(a & b) / union if union else 0.0

    def _is_near_duplicate(
        self,
        token_set: frozenset[str],
        existing: list[frozenset[str]],
    ) -> bool:
        return any(self._jaccard(token_set, e) >= self._threshold for e in existing)
