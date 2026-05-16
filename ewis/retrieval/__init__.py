"""Retrieval layer — keyword indexing, hybrid ranking, and retrieval engine.

Public API::

    from ewis.retrieval import KeywordIndex, HybridRankingEngine, RetrievalConfig, RetrievalEngine

    config = RetrievalConfig()
    keyword_index = KeywordIndex()
    engine = RetrievalEngine(store, keyword_index, config=config)

    engine.index_workflow(workflow)
    results = engine.search(SearchQuery(query="deploy service to production"))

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
]
