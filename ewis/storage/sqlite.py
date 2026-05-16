"""SQLite-backed storage implementations.

SQLiteActivityStore and SQLiteWorkflowStore implement IActivityStore and
IWorkflowStore respectively. Both use SQLAlchemy 2.0 ORM with explicit
Session management (no implicit sessions).
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from ewis.core.errors import StorageError
from ewis.core.interfaces import IActivityStore, IWorkflowStore
from ewis.core.logging import get_logger
from ewis.core.types import (
    ActivityType,
    ConfidenceLevel,
    RawActivity,
    RedactionStatus,
    Workflow,
    WorkflowStatus,
    WorkflowStep,
)
from ewis.storage.abstractions import ActivityRecord, Base, WorkflowRecord

log = get_logger(__name__)


def _make_engine(db_path: Path):
    engine = create_engine(
        f"sqlite:///{db_path}",
        echo=False,
        connect_args={"check_same_thread": False},
    )
    # Enable WAL mode for concurrent read performance.
    with engine.connect() as conn:
        conn.execute(__import__("sqlalchemy").text("PRAGMA journal_mode=WAL"))
        conn.execute(__import__("sqlalchemy").text("PRAGMA foreign_keys=ON"))
    return engine


class SQLiteActivityStore(IActivityStore):
    """SQLite implementation of IActivityStore."""

    def __init__(self, db_path: Path) -> None:
        self._engine = _make_engine(db_path)
        Base.metadata.create_all(self._engine)
        log.info("SQLiteActivityStore ready", db_path=str(db_path))

    def save(self, activity: RawActivity) -> None:
        try:
            with Session(self._engine) as session:
                record = ActivityRecord(
                    id=activity.id,
                    activity_type=activity.activity_type.value,
                    source=activity.source,
                    content=activity.content,
                    timestamp=activity.timestamp,
                    workspace=activity.workspace,
                    session_id=activity.session_id,
                    redaction_status=activity.redaction_status.value,
                    metadata_=activity.metadata,
                )
                session.merge(record)
                session.commit()
                log.debug("Activity saved", activity_id=str(activity.id))
        except Exception as exc:
            raise StorageError(f"Failed to save activity {activity.id}") from exc

    def get(self, activity_id: str) -> RawActivity | None:
        try:
            with Session(self._engine) as session:
                record = session.get(ActivityRecord, UUID(activity_id))
                return _record_to_activity(record) if record else None
        except Exception as exc:
            raise StorageError(f"Failed to get activity {activity_id}") from exc

    def list_by_type(
        self,
        activity_type: ActivityType,
        limit: int = 100,
        workspace: str | None = None,
    ) -> list[RawActivity]:
        try:
            with Session(self._engine) as session:
                stmt = (
                    select(ActivityRecord)
                    .where(ActivityRecord.activity_type == activity_type.value)
                    .order_by(ActivityRecord.timestamp.desc())
                    .limit(limit)
                )
                if workspace is not None:
                    stmt = stmt.where(ActivityRecord.workspace == workspace)
                return [_record_to_activity(r) for r in session.scalars(stmt)]
        except Exception as exc:
            raise StorageError("Failed to list activities by type") from exc

    def count(self, workspace: str | None = None) -> int:
        with Session(self._engine) as session:
            stmt = select(func.count()).select_from(ActivityRecord)
            if workspace is not None:
                stmt = stmt.where(ActivityRecord.workspace == workspace)
            return session.scalar(stmt) or 0


class SQLiteWorkflowStore(IWorkflowStore):
    """SQLite implementation of IWorkflowStore."""

    def __init__(self, db_path: Path) -> None:
        self._engine = _make_engine(db_path)
        Base.metadata.create_all(self._engine)
        log.info("SQLiteWorkflowStore ready", db_path=str(db_path))

    def save(self, workflow: Workflow) -> None:
        try:
            with Session(self._engine) as session:
                record = WorkflowRecord(
                    id=workflow.id,
                    name=workflow.name,
                    description=workflow.description,
                    steps=[step.model_dump(mode="json") for step in workflow.steps],
                    status=workflow.status.value,
                    confidence=workflow.confidence.value,
                    tags=workflow.tags,
                    source_activities=[str(a) for a in workflow.source_activities],
                    created_at=workflow.created_at,
                    updated_at=workflow.updated_at,
                    workspace=workflow.workspace,
                    metadata_=workflow.metadata,
                )
                session.merge(record)
                session.commit()
                log.debug("Workflow saved", workflow_id=str(workflow.id))
        except Exception as exc:
            raise StorageError(f"Failed to save workflow {workflow.id}") from exc

    def get(self, workflow_id: str) -> Workflow | None:
        try:
            with Session(self._engine) as session:
                record = session.get(WorkflowRecord, UUID(workflow_id))
                return _record_to_workflow(record) if record else None
        except Exception as exc:
            raise StorageError(f"Failed to get workflow {workflow_id}") from exc

    def list(
        self,
        limit: int = 50,
        offset: int = 0,
        workspace: str | None = None,
    ) -> list[Workflow]:
        try:
            with Session(self._engine) as session:
                stmt = (
                    select(WorkflowRecord)
                    .order_by(WorkflowRecord.updated_at.desc())
                    .limit(limit)
                    .offset(offset)
                )
                if workspace is not None:
                    stmt = stmt.where(WorkflowRecord.workspace == workspace)
                return [_record_to_workflow(r) for r in session.scalars(stmt)]
        except Exception as exc:
            raise StorageError("Failed to list workflows") from exc

    def delete(self, workflow_id: str) -> bool:
        try:
            with Session(self._engine) as session:
                record = session.get(WorkflowRecord, UUID(workflow_id))
                if record is None:
                    return False
                session.delete(record)
                session.commit()
                log.debug("Workflow deleted", workflow_id=workflow_id)
                return True
        except Exception as exc:
            raise StorageError(f"Failed to delete workflow {workflow_id}") from exc

    def count(self, workspace: str | None = None) -> int:
        with Session(self._engine) as session:
            stmt = select(func.count()).select_from(WorkflowRecord)
            if workspace is not None:
                stmt = stmt.where(WorkflowRecord.workspace == workspace)
            return session.scalar(stmt) or 0


def _record_to_activity(record: ActivityRecord) -> RawActivity:
    return RawActivity(
        id=record.id,
        activity_type=ActivityType(record.activity_type),
        source=record.source,
        content=record.content,
        timestamp=_ensure_utc(record.timestamp),
        workspace=record.workspace,
        session_id=record.session_id,
        redaction_status=RedactionStatus(record.redaction_status),
        metadata=record.metadata_ or {},
    )


def _record_to_workflow(record: WorkflowRecord) -> Workflow:
    return Workflow(
        id=record.id,
        name=record.name,
        description=record.description,
        steps=[WorkflowStep(**step) for step in (record.steps or [])],
        status=WorkflowStatus(record.status),
        confidence=ConfidenceLevel(record.confidence),
        tags=record.tags or [],
        source_activities=[UUID(a) for a in (record.source_activities or [])],
        created_at=_ensure_utc(record.created_at),
        updated_at=_ensure_utc(record.updated_at),
        workspace=record.workspace,
        metadata=record.metadata_ or {},
    )


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt
