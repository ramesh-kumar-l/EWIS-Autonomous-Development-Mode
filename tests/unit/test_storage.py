"""Unit tests for ewis.storage (SQLite and filesystem)."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from ewis.core.errors import PathSafetyError, StorageError
from ewis.core.types import (
    ActivityType,
    ConfidenceLevel,
    RawActivity,
    RedactionStatus,
    Workflow,
    WorkflowStatus,
    WorkflowStep,
)
from ewis.storage.filesystem import FileSystemStore
from ewis.storage.sqlite import SQLiteActivityStore, SQLiteWorkflowStore


# ---------------------------------------------------------------------------
# SQLiteActivityStore
# ---------------------------------------------------------------------------


class TestSQLiteActivityStore:
    def test_save_and_get_roundtrip(self, tmp_path: Path) -> None:
        store = SQLiteActivityStore(tmp_path / "test.db")
        activity = RawActivity(
            activity_type=ActivityType.TERMINAL_COMMAND,
            source="bash",
            content="git log --oneline",
            workspace="test",
            session_id="s-001",
            redaction_status=RedactionStatus.CLEAN,
        )
        store.save(activity)
        retrieved = store.get(str(activity.id))

        assert retrieved is not None
        assert retrieved.id == activity.id
        assert retrieved.content == "git log --oneline"
        assert retrieved.activity_type == ActivityType.TERMINAL_COMMAND
        assert retrieved.workspace == "test"
        assert retrieved.session_id == "s-001"
        assert retrieved.redaction_status == RedactionStatus.CLEAN

    def test_get_nonexistent_returns_none(self, tmp_path: Path) -> None:
        from uuid import uuid4
        store = SQLiteActivityStore(tmp_path / "test.db")
        result = store.get(str(uuid4()))
        assert result is None

    def test_count_empty(self, tmp_path: Path) -> None:
        store = SQLiteActivityStore(tmp_path / "test.db")
        assert store.count() == 0

    def test_count_increments(self, tmp_path: Path) -> None:
        store = SQLiteActivityStore(tmp_path / "test.db")
        for i in range(3):
            store.save(RawActivity(
                activity_type=ActivityType.TERMINAL_COMMAND,
                source="bash",
                content=f"cmd-{i}",
            ))
        assert store.count() == 3

    def test_list_by_type_filters_correctly(self, tmp_path: Path) -> None:
        store = SQLiteActivityStore(tmp_path / "test.db")
        store.save(RawActivity(activity_type=ActivityType.TERMINAL_COMMAND, source="bash", content="cmd1"))
        store.save(RawActivity(activity_type=ActivityType.LOG_ENTRY, source="app.log", content="log1"))
        store.save(RawActivity(activity_type=ActivityType.TERMINAL_COMMAND, source="bash", content="cmd2"))

        cmds = store.list_by_type(ActivityType.TERMINAL_COMMAND)
        assert len(cmds) == 2
        assert all(a.activity_type == ActivityType.TERMINAL_COMMAND for a in cmds)

        logs = store.list_by_type(ActivityType.LOG_ENTRY)
        assert len(logs) == 1

    def test_list_by_type_workspace_filter(self, tmp_path: Path) -> None:
        store = SQLiteActivityStore(tmp_path / "test.db")
        store.save(RawActivity(activity_type=ActivityType.TERMINAL_COMMAND, source="b", content="c1", workspace="ws-a"))
        store.save(RawActivity(activity_type=ActivityType.TERMINAL_COMMAND, source="b", content="c2", workspace="ws-b"))

        results = store.list_by_type(ActivityType.TERMINAL_COMMAND, workspace="ws-a")
        assert len(results) == 1
        assert results[0].workspace == "ws-a"

    def test_save_idempotent(self, tmp_path: Path) -> None:
        store = SQLiteActivityStore(tmp_path / "test.db")
        activity = RawActivity(
            activity_type=ActivityType.TERMINAL_COMMAND,
            source="bash",
            content="ls",
        )
        store.save(activity)
        store.save(activity)  # second save should not duplicate
        assert store.count() == 1

    def test_metadata_preserved(self, tmp_path: Path) -> None:
        store = SQLiteActivityStore(tmp_path / "test.db")
        activity = RawActivity(
            activity_type=ActivityType.TERMINAL_COMMAND,
            source="bash",
            content="cmd",
            metadata={"exit_code": 0, "shell": "zsh"},
        )
        store.save(activity)
        retrieved = store.get(str(activity.id))
        assert retrieved is not None
        assert retrieved.metadata["exit_code"] == 0
        assert retrieved.metadata["shell"] == "zsh"


# ---------------------------------------------------------------------------
# SQLiteWorkflowStore
# ---------------------------------------------------------------------------


class TestSQLiteWorkflowStore:
    def _make_workflow(self, name: str = "Test Workflow", workspace: str = "test") -> Workflow:
        step = WorkflowStep(
            sequence=1,
            activity_type=ActivityType.TERMINAL_COMMAND,
            content="git status",
            intent="Check working tree",
            timestamp=datetime.now(tz=timezone.utc),
        )
        return Workflow(
            name=name,
            description="A test workflow",
            steps=[step],
            status=WorkflowStatus.VALIDATED,
            confidence=ConfidenceLevel.HIGH,
            tags=["git"],
            workspace=workspace,
        )

    def test_save_and_get_roundtrip(self, tmp_path: Path) -> None:
        store = SQLiteWorkflowStore(tmp_path / "test.db")
        workflow = self._make_workflow()
        store.save(workflow)

        retrieved = store.get(str(workflow.id))
        assert retrieved is not None
        assert retrieved.id == workflow.id
        assert retrieved.name == workflow.name
        assert retrieved.status == WorkflowStatus.VALIDATED
        assert retrieved.confidence == ConfidenceLevel.HIGH
        assert len(retrieved.steps) == 1
        assert retrieved.steps[0].intent == "Check working tree"

    def test_get_nonexistent_returns_none(self, tmp_path: Path) -> None:
        from uuid import uuid4
        store = SQLiteWorkflowStore(tmp_path / "test.db")
        assert store.get(str(uuid4())) is None

    def test_count_empty(self, tmp_path: Path) -> None:
        store = SQLiteWorkflowStore(tmp_path / "test.db")
        assert store.count() == 0

    def test_delete_existing(self, tmp_path: Path) -> None:
        store = SQLiteWorkflowStore(tmp_path / "test.db")
        workflow = self._make_workflow()
        store.save(workflow)
        assert store.count() == 1

        deleted = store.delete(str(workflow.id))
        assert deleted is True
        assert store.count() == 0
        assert store.get(str(workflow.id)) is None

    def test_delete_nonexistent_returns_false(self, tmp_path: Path) -> None:
        from uuid import uuid4
        store = SQLiteWorkflowStore(tmp_path / "test.db")
        assert store.delete(str(uuid4())) is False

    def test_list_pagination(self, tmp_path: Path) -> None:
        store = SQLiteWorkflowStore(tmp_path / "test.db")
        for i in range(5):
            store.save(self._make_workflow(name=f"Workflow {i}"))

        page1 = store.list(limit=2, offset=0)
        page2 = store.list(limit=2, offset=2)
        assert len(page1) == 2
        assert len(page2) == 2
        ids_p1 = {str(w.id) for w in page1}
        ids_p2 = {str(w.id) for w in page2}
        assert ids_p1.isdisjoint(ids_p2)

    def test_list_workspace_filter(self, tmp_path: Path) -> None:
        store = SQLiteWorkflowStore(tmp_path / "test.db")
        store.save(self._make_workflow(name="W1", workspace="ws-a"))
        store.save(self._make_workflow(name="W2", workspace="ws-b"))

        results = store.list(workspace="ws-a")
        assert len(results) == 1
        assert results[0].workspace == "ws-a"

    def test_tags_preserved(self, tmp_path: Path) -> None:
        store = SQLiteWorkflowStore(tmp_path / "test.db")
        workflow = self._make_workflow()
        store.save(workflow)
        retrieved = store.get(str(workflow.id))
        assert retrieved is not None
        assert "git" in retrieved.tags


# ---------------------------------------------------------------------------
# FileSystemStore
# ---------------------------------------------------------------------------


class TestFileSystemStore:
    def test_write_and_read_roundtrip(self, tmp_path: Path) -> None:
        store = FileSystemStore(tmp_path / "playbooks")
        content = "# Deploy Playbook\n\n1. Run migration\n2. Deploy service"
        path = store.write("deploy-playbook", content)
        assert path.exists()
        assert store.read("deploy-playbook") == content

    def test_read_nonexistent_returns_none(self, tmp_path: Path) -> None:
        store = FileSystemStore(tmp_path / "playbooks")
        assert store.read("does-not-exist") is None

    def test_delete_existing(self, tmp_path: Path) -> None:
        store = FileSystemStore(tmp_path / "playbooks")
        store.write("test-file", "content")
        assert store.delete("test-file") is True
        assert store.read("test-file") is None

    def test_delete_nonexistent_returns_false(self, tmp_path: Path) -> None:
        store = FileSystemStore(tmp_path / "playbooks")
        assert store.delete("ghost-file") is False

    def test_list_files(self, tmp_path: Path) -> None:
        store = FileSystemStore(tmp_path / "playbooks")
        store.write("alpha", "a")
        store.write("beta", "b")
        files = store.list_files()
        names = [f.stem for f in files]
        assert "alpha" in names
        assert "beta" in names

    def test_json_roundtrip(self, tmp_path: Path) -> None:
        store = FileSystemStore(tmp_path / "exports")
        data = {"name": "test", "steps": [1, 2, 3], "meta": {"k": "v"}}
        store.write_json("export-1", data)
        result = store.read_json("export-1")
        assert result == data

    def test_path_traversal_rejected(self, tmp_path: Path) -> None:
        store = FileSystemStore(tmp_path / "playbooks")
        with pytest.raises(PathSafetyError):
            store.write("../../../etc/passwd", "malicious")

    def test_empty_name_rejected(self, tmp_path: Path) -> None:
        store = FileSystemStore(tmp_path / "playbooks")
        with pytest.raises(PathSafetyError):
            store.write("", "content")

    def test_special_chars_sanitized(self, tmp_path: Path) -> None:
        store = FileSystemStore(tmp_path / "playbooks")
        # Should not raise — special chars get replaced with underscores
        path = store.write("my workflow: version 1.0", "content")
        assert path.exists()

    def test_exists(self, tmp_path: Path) -> None:
        store = FileSystemStore(tmp_path / "playbooks")
        assert not store.exists("x")
        store.write("x", "hello")
        assert store.exists("x")
