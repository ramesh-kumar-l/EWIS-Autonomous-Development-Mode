"""Core domain types for EWIS.

All types are immutable Pydantic v2 models. UUIDs are auto-generated on
construction. Enums use str bases for direct JSON serialization without
custom encoders.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


class ActivityType(str, Enum):
    TERMINAL_COMMAND = "terminal_command"
    LOG_ENTRY = "log_entry"
    SCRIPT_EXECUTION = "script_execution"
    AI_CHAT = "ai_chat"
    GIT_COMMIT = "git_commit"
    GIT_DIFF = "git_diff"
    FILE_CHANGE = "file_change"
    ERROR_TRACE = "error_trace"
    BUILD_OUTPUT = "build_output"
    TEST_RUN = "test_run"
    DEPLOY_EVENT = "deploy_event"


class WorkflowStatus(str, Enum):
    DRAFT = "draft"
    VALIDATED = "validated"
    PUBLISHED = "published"
    DEPRECATED = "deprecated"


class ConfidenceLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CERTAIN = "certain"

    def __lt__(self, other: ConfidenceLevel) -> bool:
        order = [self.LOW, self.MEDIUM, self.HIGH, self.CERTAIN]
        return order.index(self) < order.index(other)

    def __le__(self, other: ConfidenceLevel) -> bool:
        return self == other or self < other

    def __gt__(self, other: ConfidenceLevel) -> bool:
        return not self <= other

    def __ge__(self, other: ConfidenceLevel) -> bool:
        return not self < other


class RedactionStatus(str, Enum):
    CLEAN = "clean"
    REDACTED = "redacted"
    PENDING = "pending"


class RawActivity(BaseModel):
    """The atomic unit of ingestion. Everything entering EWIS becomes a RawActivity."""

    model_config = {"frozen": True}

    id: UUID = Field(default_factory=uuid4)
    activity_type: ActivityType
    source: str
    content: str
    timestamp: datetime = Field(default_factory=_utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)
    workspace: str | None = None
    session_id: str | None = None
    redaction_status: RedactionStatus = RedactionStatus.PENDING


class WorkflowStep(BaseModel):
    """A single step within an extracted workflow."""

    model_config = {"frozen": True}

    id: UUID = Field(default_factory=uuid4)
    sequence: int
    activity_type: ActivityType
    content: str
    intent: str
    timestamp: datetime
    duration_ms: int | None = None
    exit_code: int | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class Workflow(BaseModel):
    """A named, described sequence of steps with provenance and confidence scoring."""

    id: UUID = Field(default_factory=uuid4)
    name: str
    description: str
    steps: list[WorkflowStep]
    status: WorkflowStatus = WorkflowStatus.DRAFT
    confidence: ConfidenceLevel = ConfidenceLevel.LOW
    tags: list[str] = Field(default_factory=list)
    source_activities: list[UUID] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)
    workspace: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class WorkflowTemplate(BaseModel):
    """Generalized workflow pattern abstracted from multiple Workflow instances."""

    id: UUID = Field(default_factory=uuid4)
    name: str
    description: str
    pattern: str
    steps: list[str]
    parameters: dict[str, str] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)
    source_workflows: list[UUID] = Field(default_factory=list)
    usage_count: int = 0
    confidence: ConfidenceLevel = ConfidenceLevel.LOW
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)


class IngestionResult(BaseModel):
    """Return value from any IActivityIngester.ingest() call."""

    model_config = {"frozen": True}

    activity_id: UUID
    success: bool
    activity_type: ActivityType
    redacted: bool = False
    error: str | None = None
    warnings: list[str] = Field(default_factory=list)
    processing_ms: int = 0


class RetrievalResult(BaseModel):
    """A single ranked result from the retrieval system."""

    model_config = {"frozen": True}

    workflow_id: UUID
    workflow: Workflow
    score: float
    confidence: ConfidenceLevel
    explanation: str
    matched_terms: list[str] = Field(default_factory=list)


class SearchQuery(BaseModel):
    """Input to the retrieval system."""

    model_config = {"frozen": True}

    query: str
    limit: int = Field(default=5, ge=1, le=50)
    min_confidence: ConfidenceLevel = ConfidenceLevel.LOW
    tags: list[str] = Field(default_factory=list)
    workspace: str | None = None
    activity_types: list[ActivityType] = Field(default_factory=list)
    include_drafts: bool = False


class OperationalContext(BaseModel):
    """Contextual snapshot for improving retrieval relevance."""

    model_config = {"frozen": True}

    current_command: str | None = None
    current_directory: str | None = None
    recent_errors: list[str] = Field(default_factory=list)
    recent_commands: list[str] = Field(default_factory=list)
    workspace: str | None = None
    tags: list[str] = Field(default_factory=list)
