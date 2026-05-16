"""Unit tests for ewis.core.types."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

import pytest

from ewis.core.types import (
    ActivityType,
    ConfidenceLevel,
    IngestionResult,
    OperationalContext,
    RawActivity,
    RedactionStatus,
    RetrievalResult,
    SearchQuery,
    Workflow,
    WorkflowStatus,
    WorkflowStep,
    WorkflowTemplate,
)


class TestRawActivity:
    def test_auto_generates_id(self) -> None:
        a = RawActivity(activity_type=ActivityType.TERMINAL_COMMAND, source="bash", content="ls")
        assert isinstance(a.id, UUID)

    def test_default_redaction_status_is_pending(self) -> None:
        a = RawActivity(activity_type=ActivityType.TERMINAL_COMMAND, source="bash", content="ls")
        assert a.redaction_status == RedactionStatus.PENDING

    def test_default_metadata_is_empty(self) -> None:
        a = RawActivity(activity_type=ActivityType.TERMINAL_COMMAND, source="bash", content="ls")
        assert a.metadata == {}

    def test_timestamp_is_utc(self) -> None:
        a = RawActivity(activity_type=ActivityType.TERMINAL_COMMAND, source="bash", content="ls")
        assert a.timestamp.tzinfo is not None

    def test_frozen_model_is_immutable(self) -> None:
        a = RawActivity(activity_type=ActivityType.TERMINAL_COMMAND, source="bash", content="ls")
        with pytest.raises(Exception):
            a.content = "modified"  # type: ignore[misc]

    def test_all_activity_types_valid(self) -> None:
        for atype in ActivityType:
            a = RawActivity(activity_type=atype, source="test", content="data")
            assert a.activity_type == atype


class TestConfidenceLevel:
    def test_ordering_low_lt_medium(self) -> None:
        assert ConfidenceLevel.LOW < ConfidenceLevel.MEDIUM

    def test_ordering_medium_lt_high(self) -> None:
        assert ConfidenceLevel.MEDIUM < ConfidenceLevel.HIGH

    def test_ordering_high_lt_certain(self) -> None:
        assert ConfidenceLevel.HIGH < ConfidenceLevel.CERTAIN

    def test_equality(self) -> None:
        assert ConfidenceLevel.HIGH == ConfidenceLevel.HIGH

    def test_ge(self) -> None:
        assert ConfidenceLevel.CERTAIN >= ConfidenceLevel.HIGH
        assert ConfidenceLevel.HIGH >= ConfidenceLevel.HIGH


class TestWorkflow:
    def test_auto_generates_id(self) -> None:
        w = Workflow(name="Test", description="desc", steps=[])
        assert isinstance(w.id, UUID)

    def test_default_status_draft(self) -> None:
        w = Workflow(name="Test", description="desc", steps=[])
        assert w.status == WorkflowStatus.DRAFT

    def test_default_confidence_low(self) -> None:
        w = Workflow(name="Test", description="desc", steps=[])
        assert w.confidence == ConfidenceLevel.LOW

    def test_default_tags_empty(self) -> None:
        w = Workflow(name="Test", description="desc", steps=[])
        assert w.tags == []

    def test_steps_preserved(self) -> None:
        step = WorkflowStep(
            sequence=1,
            activity_type=ActivityType.TERMINAL_COMMAND,
            content="git status",
            intent="check status",
            timestamp=datetime.now(tz=timezone.utc),
        )
        w = Workflow(name="Test", description="desc", steps=[step])
        assert len(w.steps) == 1
        assert w.steps[0].sequence == 1


class TestSearchQuery:
    def test_defaults(self) -> None:
        q = SearchQuery(query="deploy kubernetes")
        assert q.limit == 5
        assert q.min_confidence == ConfidenceLevel.LOW
        assert q.tags == []
        assert q.workspace is None
        assert q.include_drafts is False

    def test_limit_bounds(self) -> None:
        with pytest.raises(Exception):
            SearchQuery(query="x", limit=0)
        with pytest.raises(Exception):
            SearchQuery(query="x", limit=51)

    def test_frozen(self) -> None:
        q = SearchQuery(query="test")
        with pytest.raises(Exception):
            q.limit = 10  # type: ignore[misc]


class TestIngestionResult:
    def test_success_defaults(self) -> None:
        from uuid import uuid4
        r = IngestionResult(
            activity_id=uuid4(),
            success=True,
            activity_type=ActivityType.TERMINAL_COMMAND,
        )
        assert r.redacted is False
        assert r.error is None
        assert r.warnings == []
        assert r.processing_ms == 0
