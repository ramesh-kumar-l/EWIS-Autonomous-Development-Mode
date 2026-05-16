"""BM25-style keyword index for EWIS workflow retrieval.

KeywordIndex is the always-available retrieval fallback — it requires no
external dependencies and no GPU or model download. Optional FAISS-based
vector search is layered on top in the ewis[ml] extras.

Scoring model
-------------
- Term frequency is normalized via BM25 (k1=1.5, b=0.75).
- A phrase match boost (+0.20) is applied when the full query string appears
  as a substring in the indexed text (case-insensitive).
- All per-query scores are normalized to [0.0, 1.0] relative to the highest-
  scoring candidate so results are always comparable across queries.

Persistence
-----------
Pass ``persist_path`` to keep the index across restarts. ``flush()`` writes
the in-memory state to JSON. The next ``__init__`` call with the same path
reloads it automatically. Corrupt or missing files are handled gracefully.
"""

from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from ewis.core.interfaces import IVectorIndex
from ewis.core.logging import get_logger

_log = get_logger(__name__)

_BM25_K1: float = 1.5
_BM25_B: float = 0.75
_PHRASE_BOOST: float = 0.20


def _tokenize(text: str) -> list[str]:
    """Lowercase and split text into alphanumeric tokens."""
    return re.findall(r"[a-z0-9]+", text.lower())


class KeywordIndex(IVectorIndex):
    """In-memory BM25 keyword index with optional disk persistence.

    Parameters
    ----------
    persist_path:
        Optional path to a JSON file for persistence across restarts.
        Created on ``flush()``, loaded on ``__init__`` if it exists.

    Thread safety: not thread-safe; wrap in a lock if shared across threads.
    """

    def __init__(self, persist_path: Path | None = None) -> None:
        self._persist_path = persist_path
        self._docs: dict[str, str] = {}
        self._token_lists: dict[str, list[str]] = {}
        self._inverted: dict[str, set[str]] = defaultdict(set)

        if persist_path is not None and persist_path.exists():
            self._load(persist_path)

    # ------------------------------------------------------------------
    # IVectorIndex
    # ------------------------------------------------------------------

    def index(self, workflow_id: str, text: str) -> None:
        """Add or update a workflow's text in the keyword index.

        Re-indexing the same ``workflow_id`` replaces the previous entry.
        """
        self._remove_from_inverted(workflow_id)

        self._docs[workflow_id] = text
        tokens = _tokenize(text)
        self._token_lists[workflow_id] = tokens
        for term in set(tokens):
            self._inverted[term].add(workflow_id)

        _log.debug(
            "workflow_indexed",
            workflow_id=workflow_id,
            unique_terms=len(set(tokens)),
        )

    def search(self, query: str, limit: int = 5) -> list[tuple[str, float]]:
        """Return (workflow_id, score) pairs sorted by relevance descending.

        Scores are normalized to [0.0, 1.0] relative to the top candidate.
        Returns an empty list when the index is empty or no tokens match.
        """
        query_terms = _tokenize(query)
        if not query_terms or not self._docs:
            return []

        n_docs = len(self._docs)
        total_tokens = sum(len(t) for t in self._token_lists.values())
        avg_dl = total_tokens / n_docs if n_docs > 0 else 1.0

        raw_scores: dict[str, float] = defaultdict(float)

        # BM25 term-frequency scoring
        for term in set(query_terms):
            candidate_ids = self._inverted.get(term)
            if not candidate_ids:
                continue
            df = len(candidate_ids)
            idf = math.log((n_docs - df + 0.5) / (df + 0.5) + 1.0)
            for wid in candidate_ids:
                tokens = self._token_lists[wid]
                dl = len(tokens)
                tf = tokens.count(term)
                tf_norm = (tf * (_BM25_K1 + 1.0)) / (
                    tf + _BM25_K1 * (1.0 - _BM25_B + _BM25_B * dl / avg_dl)
                )
                raw_scores[wid] += idf * tf_norm

        # Phrase match boost (applied before normalization)
        query_lower = query.lower()
        for wid, text in self._docs.items():
            if query_lower in text.lower():
                raw_scores[wid] += _PHRASE_BOOST

        if not raw_scores:
            return []

        max_score = max(raw_scores.values())
        if max_score <= 0.0:
            return []

        normalized = {
            wid: min(score / max_score, 1.0)
            for wid, score in raw_scores.items()
        }

        ranked = sorted(normalized.items(), key=lambda x: x[1], reverse=True)
        return ranked[:limit]

    def remove(self, workflow_id: str) -> None:
        """Remove a workflow from the index. No-op if not indexed."""
        if workflow_id not in self._docs:
            return
        self._remove_from_inverted(workflow_id)
        del self._docs[workflow_id]
        del self._token_lists[workflow_id]
        _log.debug("workflow_removed_from_index", workflow_id=workflow_id)

    def count(self) -> int:
        """Return the number of indexed workflows."""
        return len(self._docs)

    def flush(self) -> None:
        """Persist the in-memory index to disk. No-op if no persist_path."""
        if self._persist_path is None:
            return
        self._persist_path.parent.mkdir(parents=True, exist_ok=True)
        data: dict[str, Any] = {
            "docs": self._docs,
            "tokens": self._token_lists,
        }
        self._persist_path.write_text(
            json.dumps(data, ensure_ascii=False), encoding="utf-8"
        )
        _log.debug(
            "keyword_index_flushed",
            path=str(self._persist_path),
            count=len(self._docs),
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _remove_from_inverted(self, workflow_id: str) -> None:
        for term in self._token_lists.get(workflow_id, []):
            self._inverted[term].discard(workflow_id)

    def _load(self, path: Path) -> None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            self._docs = data.get("docs", {})
            self._token_lists = data.get("tokens", {})
            for wid, tokens in self._token_lists.items():
                for term in set(tokens):
                    self._inverted[term].add(wid)
            _log.info(
                "keyword_index_loaded",
                path=str(path),
                count=len(self._docs),
            )
        except Exception as exc:
            _log.warning(
                "keyword_index_load_failed",
                path=str(path),
                error=str(exc),
            )
