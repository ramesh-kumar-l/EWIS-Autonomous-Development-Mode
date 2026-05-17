"""Optional FAISS-backed vector index for semantic search.

This module requires the ``ewis[ml]`` extras::

    pip install ewis[ml]

If the extras are not installed, importing ``FaissVectorIndex`` raises
``ImportError`` with a clear install hint. This keeps the base ``ewis``
install free of heavy ML dependencies for environments that don't need them.

Usage::

    from ewis.retrieval.faiss_index import FaissVectorIndex

    idx = FaissVectorIndex(model_name="all-MiniLM-L6-v2")
    idx.index("wf-001", "kubernetes pod debugging restart rollout")
    results = idx.search("debug pod crash", limit=5)
    # → [("wf-001", 0.92), ...]
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from ewis.core.interfaces import IVectorIndex
from ewis.core.logging import get_logger

_log = get_logger(__name__)

_ML_INSTALL_HINT = (
    "FAISS vector search requires the 'ml' extras:\n"
    "  pip install ewis[ml]\n"
    "or:\n"
    "  pip install sentence-transformers faiss-cpu"
)


def _require_ml() -> tuple[Any, Any]:
    """Return (SentenceTransformer, faiss) or raise ImportError with install hint."""
    try:
        from sentence_transformers import SentenceTransformer  # type: ignore[import-untyped]
    except ImportError as exc:
        raise ImportError(_ML_INSTALL_HINT) from exc
    try:
        import faiss  # type: ignore[import-untyped]
    except ImportError as exc:
        raise ImportError(_ML_INSTALL_HINT) from exc
    return SentenceTransformer, faiss


class FaissVectorIndex(IVectorIndex):
    """Semantic similarity search backed by FAISS and sentence-transformers.

    All vectors live in memory. Call ``flush()`` to persist the index and
    the ID map to ``persist_path``. Pass the same path on construction to
    reload automatically.

    Thread-safe: a single ``threading.Lock`` guards all state mutations.

    Parameters
    ----------
    model_name:
        HuggingFace sentence-transformers model ID. Default: all-MiniLM-L6-v2
        (384-dimensional embeddings, ~80 MB download on first use).
    persist_path:
        Directory to store the FAISS index file and the ID map JSON.
        If the directory already contains a saved index, it is loaded
        automatically on construction.
    normalize:
        When True (default), vectors are L2-normalised before indexing so
        that inner-product search is equivalent to cosine similarity.
    """

    def __init__(
        self,
        model_name: str = "all-MiniLM-L6-v2",
        persist_path: Path | None = None,
        normalize: bool = True,
    ) -> None:
        SentenceTransformer, faiss = _require_ml()

        self._model_name = model_name
        self._persist_path = persist_path
        self._normalize = normalize
        self._lock = threading.Lock()

        self._model = SentenceTransformer(model_name)
        self._dim: int = self._model.get_sentence_embedding_dimension()

        import faiss as _faiss  # type: ignore[import-untyped]

        self._faiss = _faiss

        # FAISS index: inner-product (cosine when vectors are normalised)
        self._index = _faiss.IndexFlatIP(self._dim)

        # Ordered list mapping FAISS row → workflow_id string
        self._ids: list[str] = []

        if persist_path is not None:
            self._try_load(persist_path)

    # ------------------------------------------------------------------
    # IVectorIndex
    # ------------------------------------------------------------------

    def index(self, workflow_id: str, text: str) -> None:
        """Embed ``text`` and add (or replace) the entry for ``workflow_id``."""
        vector = self._embed(text)

        with self._lock:
            if workflow_id in self._ids:
                # Replace: rebuild index without the old entry then re-add
                self._rebuild_without(workflow_id)

            self._index.add(vector)
            self._ids.append(workflow_id)

        _log.debug("faiss_indexed", workflow_id=workflow_id)

    def search(self, query: str, limit: int = 5) -> list[tuple[str, float]]:
        """Return (workflow_id, score) pairs sorted by cosine similarity descending."""
        if self.count() == 0:
            return []

        vector = self._embed(query)
        with self._lock:
            k = min(limit, len(self._ids))
            distances, indices = self._index.search(vector, k)

        results: list[tuple[str, float]] = []
        for dist, idx in zip(distances[0], indices[0]):
            if idx < 0 or idx >= len(self._ids):
                continue
            # Cosine scores from normalised IP are in [-1, 1]; clamp to [0, 1]
            score = float(max(0.0, min(1.0, dist)))
            results.append((self._ids[idx], score))

        return results

    def remove(self, workflow_id: str) -> None:
        """Remove ``workflow_id`` from the index (no-op if absent)."""
        with self._lock:
            if workflow_id not in self._ids:
                return
            self._rebuild_without(workflow_id)
        _log.debug("faiss_removed", workflow_id=workflow_id)

    def count(self) -> int:
        with self._lock:
            return len(self._ids)

    def flush(self) -> None:
        """Write the FAISS index and ID map to ``persist_path``."""
        if self._persist_path is None:
            _log.warning("faiss_flush_no_path")
            return

        self._persist_path.mkdir(parents=True, exist_ok=True)
        index_file = self._persist_path / "faiss.index"
        ids_file = self._persist_path / "faiss_ids.json"

        with self._lock:
            self._faiss.write_index(self._index, str(index_file))
            ids_snapshot = list(self._ids)

        ids_file.write_text(json.dumps(ids_snapshot), encoding="utf-8")
        _log.info("faiss_flushed", path=str(self._persist_path), count=len(ids_snapshot))

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _embed(self, text: str):
        """Return a (1, dim) float32 numpy array for ``text``."""
        import numpy as np  # type: ignore[import-untyped]

        vec = self._model.encode([text], convert_to_numpy=True).astype(np.float32)
        if self._normalize:
            self._faiss.normalize_L2(vec)
        return vec

    def _rebuild_without(self, exclude_id: str) -> None:
        """Rebuild the in-memory FAISS index skipping ``exclude_id``.

        Must be called while holding ``self._lock``.
        """
        import numpy as np  # type: ignore[import-untyped]

        kept_ids: list[str] = []
        new_index = self._faiss.IndexFlatIP(self._dim)

        if self._index.ntotal > 0:
            # Reconstruct all stored vectors then re-add the ones we keep
            all_vectors = np.zeros((self._index.ntotal, self._dim), dtype=np.float32)
            for row in range(self._index.ntotal):
                self._index.reconstruct(row, all_vectors[row])

            for row, wid in enumerate(self._ids):
                if wid == exclude_id:
                    continue
                new_index.add(all_vectors[row : row + 1])
                kept_ids.append(wid)

        self._index = new_index
        self._ids = kept_ids

    def _try_load(self, path: Path) -> None:
        """Load a previously flushed index. Silent no-op if files are absent."""
        index_file = path / "faiss.index"
        ids_file = path / "faiss_ids.json"

        if not index_file.exists() or not ids_file.exists():
            return

        try:
            loaded = self._faiss.read_index(str(index_file))
            ids = json.loads(ids_file.read_text(encoding="utf-8"))
            if not isinstance(ids, list):
                raise ValueError("faiss_ids.json must be a JSON array")

            with self._lock:
                self._index = loaded
                self._ids = ids

            _log.info("faiss_loaded", path=str(path), count=len(ids))
        except Exception as exc:  # noqa: BLE001
            _log.warning("faiss_load_failed", path=str(path), error=str(exc))
