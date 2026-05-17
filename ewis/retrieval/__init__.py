"""Retrieval layer — keyword indexing, hybrid ranking, and retrieval engine.

Public API::

    from ewis.retrieval import KeywordIndex, HybridRankingEngine, RetrievalConfig, RetrievalEngine

    config = RetrievalConfig()
    keyword_index = KeywordIndex()
    engine = RetrievalEngine(store, keyword_index, config=config)

    engine.index_workflow(workflow)
    results = engine.search(SearchQuery(query="deploy service to production"))

Optional ML-powered vector search (requires ``pip install ewis[ml]``)::

    from ewis.retrieval import FaissVectorIndex

    vector_index = FaissVectorIndex()
    engine = RetrievalEngine(store, keyword_index, vector_index=vector_index)

All search is local — no network calls, no cloud uploads.
"""

from ewis.retrieval.engine import RetrievalEngine
from ewis.retrieval.index import KeywordIndex
from ewis.retrieval.ranking import HybridRankingEngine, RetrievalConfig

__all__ = [
    "KeywordIndex",
    "HybridRankingEngine",
    "RetrievalConfig",
    "RetrievalEngine",
    "FaissVectorIndex",
]

# FaissVectorIndex is imported lazily so the base package loads without ml deps.
def __getattr__(name: str):
    if name == "FaissVectorIndex":
        from ewis.retrieval.faiss_index import FaissVectorIndex
        return FaissVectorIndex
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
