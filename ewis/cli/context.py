"""CLI execution context — wires config, storage, indexing, and retrieval together."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ewis.config.settings import EWISConfig
from ewis.retrieval.engine import RetrievalEngine
from ewis.retrieval.index import KeywordIndex
from ewis.retrieval.ranking import RetrievalConfig
from ewis.storage.sqlite import SQLiteActivityStore, SQLiteWorkflowStore


@dataclass
class CLIContext:
    """Lazily-initialized runtime context shared across all CLI commands.

    Stores are created on first access to avoid unnecessary database
    connections when the user runs --help.
    """

    config: EWISConfig
    _activity_store: SQLiteActivityStore | None = field(default=None, init=False, repr=False)
    _workflow_store: SQLiteWorkflowStore | None = field(default=None, init=False, repr=False)
    _dirs_ensured: bool = field(default=False, init=False, repr=False)

    def _ensure_dirs(self) -> None:
        if not self._dirs_ensured:
            self.config.ensure_directories()
            self._dirs_ensured = True

    @property
    def activity_store(self) -> SQLiteActivityStore:
        if self._activity_store is None:
            self._ensure_dirs()
            self._activity_store = SQLiteActivityStore(self.config.storage.db_path)
        return self._activity_store

    @property
    def workflow_store(self) -> SQLiteWorkflowStore:
        if self._workflow_store is None:
            self._ensure_dirs()
            self._workflow_store = SQLiteWorkflowStore(self.config.storage.db_path)
        return self._workflow_store

    @property
    def _index_path(self) -> Path:
        return self.config.storage.index_dir / "keyword_index.json"

    def make_keyword_index(self) -> KeywordIndex:
        """Return a KeywordIndex backed by the persisted index file (if it exists)."""
        return KeywordIndex(persist_path=self._index_path)

    def make_retrieval_engine(self) -> tuple[RetrievalEngine, KeywordIndex]:
        """Return a (RetrievalEngine, KeywordIndex) pair ready for search.

        If the keyword index is empty, all stored workflows are loaded into it
        so that the first search after a fresh install returns results.
        """
        keyword_index = self.make_keyword_index()
        if keyword_index.count() == 0:
            self._hydrate_index(keyword_index)

        retrieval_cfg = RetrievalConfig(
            default_limit=self.config.retrieval.default_limit,
            min_score_threshold=self.config.retrieval.min_score_threshold,
            use_vector_search=False,
            use_keyword_search=self.config.retrieval.use_keyword_search,
        )
        engine = RetrievalEngine(self.workflow_store, keyword_index, config=retrieval_cfg)
        return engine, keyword_index

    def _hydrate_index(self, index: KeywordIndex) -> None:
        """Index all stored workflows into a keyword index."""
        for workflow in self.workflow_store.list(limit=10_000):
            text = (
                f"{workflow.name}. {workflow.description}. "
                + " ".join(s.intent for s in workflow.steps)
            )
            index.index(str(workflow.id), text)

    def flush_index(self, index: KeywordIndex) -> None:
        """Persist keyword index state to disk."""
        self.config.storage.index_dir.mkdir(parents=True, exist_ok=True)
        if index._persist_path is None:
            index._persist_path = self._index_path
        index.flush()

    def rebuild_index(self) -> None:
        """Rebuild the keyword index from all stored workflows and flush to disk."""
        keyword_index = KeywordIndex(persist_path=self._index_path)
        self._hydrate_index(keyword_index)
        self.flush_index(keyword_index)
