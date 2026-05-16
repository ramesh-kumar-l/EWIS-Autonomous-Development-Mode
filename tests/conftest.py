"""Shared test fixtures for all EWIS test suites."""

from __future__ import annotations

import tempfile
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import pytest

from ewis.config.settings import EWISConfig, IngestionConfig, StorageConfig
from ewis.core.types import (
    ActivityType,
    ConfidenceLevel,
    RawActivity,
    RedactionStatus,
    Workflow,
    WorkflowStep,
    WorkflowStatus,
)


@pytest.fixture
def tmp_path_unique(tmp_path: Path) -> Path:
    return tmp_path / str(uuid4())[:8]


@pytest.fixture
def test_config(tmp_path: Path) -> EWISConfig:
    return EWISConfig(
        workspace="test",
        storage=StorageConfig(
            db_path=tmp_path / "test.db",
            playbook_dir=tmp_path / "playbooks",
            index_dir=tmp_path / "index",
        ),
        ingestion=IngestionConfig(redact_secrets=False),
    )


@pytest.fixture
def sample_terminal_activity() -> RawActivity:
    return RawActivity(
        activity_type=ActivityType.TERMINAL_COMMAND,
        source="bash",
        content="git status",
        workspace="test",
        session_id="session-001",
        redaction_status=RedactionStatus.CLEAN,
    )


@pytest.fixture
def sample_workflow(sample_terminal_activity: RawActivity) -> Workflow:
    step = WorkflowStep(
        sequence=1,
        activity_type=ActivityType.TERMINAL_COMMAND,
        content="git status",
        intent="Check working tree status",
        timestamp=datetime.now(tz=timezone.utc),
    )
    return Workflow(
        name="Check Git Status",
        description="Inspect the working tree state before committing",
        steps=[step],
        status=WorkflowStatus.VALIDATED,
        confidence=ConfidenceLevel.HIGH,
        tags=["git", "vcs"],
        source_activities=[sample_terminal_activity.id],
        workspace="test",
    )
