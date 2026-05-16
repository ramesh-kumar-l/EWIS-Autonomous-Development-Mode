"""Storage backends for EWIS.

SQLite (via SQLAlchemy) for structured data.
Filesystem for playbook files and exports.
"""

from ewis.storage.abstractions import ActivityRecord, Base, WorkflowRecord, WorkflowTemplateRecord
from ewis.storage.filesystem import FileSystemStore
from ewis.storage.sqlite import SQLiteActivityStore, SQLiteWorkflowStore

__all__ = [
    "Base",
    "ActivityRecord",
    "WorkflowRecord",
    "WorkflowTemplateRecord",
    "SQLiteActivityStore",
    "SQLiteWorkflowStore",
    "FileSystemStore",
]
