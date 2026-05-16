"""Abstract interfaces for all EWIS extension points.

Every major component is defined here as an ABC. Concrete implementations
live in their respective modules. This file is the contract layer — it must
remain stable even as implementations evolve.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ewis.core.types import (
        ActivityType,
        IngestionResult,
        OperationalContext,
        RawActivity,
        RetrievalResult,
        SearchQuery,
        Workflow,
        WorkflowTemplate,
    )


class IActivityIngester(ABC):
    """Contract for all activity ingestion sources."""

    @abstractmethod
    def can_handle(self, source: str) -> bool:
        """Return True if this ingester handles the given source identifier."""

    @abstractmethod
    def ingest(self, source: str, content: str, **kwargs: Any) -> IngestionResult:
        """Parse raw content into a RawActivity and persist it."""

    @property
    @abstractmethod
    def activity_type(self) -> ActivityType:
        """Return the ActivityType this ingester produces."""


class IWorkflowExtractor(ABC):
    """Contract for workflow extraction from raw activities."""

    @abstractmethod
    def extract(self, activities: list[RawActivity]) -> list[Workflow]:
        """Extract structured workflows from a sequence of raw activities."""

    @abstractmethod
    def confidence(self, workflow: Workflow) -> float:
        """Score the extraction confidence for a workflow (0.0–1.0)."""


class IVectorIndex(ABC):
    """Contract for vector storage and semantic similarity search."""

    @abstractmethod
    def index(self, workflow_id: str, text: str) -> None:
        """Add or update a workflow's text in the vector index."""

    @abstractmethod
    def search(self, query: str, limit: int = 5) -> list[tuple[str, float]]:
        """Return (workflow_id, score) pairs sorted by relevance descending."""

    @abstractmethod
    def remove(self, workflow_id: str) -> None:
        """Remove a workflow from the index."""

    @abstractmethod
    def count(self) -> int:
        """Return the number of indexed entries."""

    @abstractmethod
    def flush(self) -> None:
        """Persist any in-memory index state to disk."""


class IWorkflowStore(ABC):
    """Contract for persistent workflow storage."""

    @abstractmethod
    def save(self, workflow: Workflow) -> None:
        """Persist a workflow (insert or update)."""

    @abstractmethod
    def get(self, workflow_id: str) -> Workflow | None:
        """Return a workflow by ID, or None if not found."""

    @abstractmethod
    def list(
        self,
        limit: int = 50,
        offset: int = 0,
        workspace: str | None = None,
    ) -> list[Workflow]:
        """List workflows with pagination and optional workspace filter."""

    @abstractmethod
    def delete(self, workflow_id: str) -> bool:
        """Delete a workflow. Returns True if deleted, False if not found."""

    @abstractmethod
    def count(self, workspace: str | None = None) -> int:
        """Return the total number of stored workflows."""


class IActivityStore(ABC):
    """Contract for persistent raw activity storage."""

    @abstractmethod
    def save(self, activity: RawActivity) -> None:
        """Persist a raw activity."""

    @abstractmethod
    def get(self, activity_id: str) -> RawActivity | None:
        """Return an activity by ID, or None if not found."""

    @abstractmethod
    def list_by_type(
        self,
        activity_type: ActivityType,
        limit: int = 100,
        workspace: str | None = None,
    ) -> list[RawActivity]:
        """List activities of a given type with optional workspace filter."""

    @abstractmethod
    def count(self, workspace: str | None = None) -> int:
        """Return the total number of stored activities."""


class IPlaybookGenerator(ABC):
    """Contract for playbook generation from workflows."""

    @abstractmethod
    def generate(self, workflow: Workflow) -> str:
        """Render a workflow into a playbook string."""

    @property
    @abstractmethod
    def format(self) -> str:
        """Return the output format identifier (e.g. 'markdown', 'yaml', 'json')."""

    @property
    @abstractmethod
    def extension(self) -> str:
        """Return the file extension for this format (e.g. 'md', 'yaml', 'json')."""


class IMetricsCollector(ABC):
    """Contract for operational metrics collection."""

    @abstractmethod
    def increment(self, metric: str, value: int = 1, tags: dict[str, str] | None = None) -> None:
        """Increment a counter metric."""

    @abstractmethod
    def timing(self, metric: str, duration_ms: int, tags: dict[str, str] | None = None) -> None:
        """Record a timing measurement in milliseconds."""

    @abstractmethod
    def gauge(self, metric: str, value: float, tags: dict[str, str] | None = None) -> None:
        """Record a point-in-time gauge value."""

    @abstractmethod
    def snapshot(self) -> dict[str, Any]:
        """Return all current metric values as a dictionary."""


class ISecretRedactor(ABC):
    """Contract for secret detection and content redaction."""

    @abstractmethod
    def redact(self, content: str) -> tuple[str, bool]:
        """Return (redacted_content, was_redacted). Must not raise on malformed input."""

    @abstractmethod
    def detect(self, content: str) -> list[str]:
        """Return the list of detected secret type names without modifying content."""


class IRankingEngine(ABC):
    """Contract for workflow ranking and scoring."""

    @abstractmethod
    def score(
        self,
        query: SearchQuery,
        workflow: Workflow,
        vector_score: float,
        keyword_score: float,
        context: OperationalContext | None = None,
    ) -> float:
        """Compute the final composite score for a workflow given a query."""

    @abstractmethod
    def explain(
        self,
        query: SearchQuery,
        workflow: Workflow,
        final_score: float,
        matched_terms: list[str],
    ) -> str:
        """Generate a human-readable explanation for a retrieval result."""
