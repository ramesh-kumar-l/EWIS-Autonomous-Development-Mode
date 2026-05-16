"""Shared serialization utilities for playbook generators.

Converts Workflow objects to plain Python dicts with all UUIDs and datetimes
stringified and enum values reduced to their string representations.
Both YAML and JSON generators import from here to ensure format consistency.
"""

from __future__ import annotations

from typing import Any

from ewis.core.types import Workflow


def workflow_to_dict(workflow: Workflow) -> dict[str, Any]:
    """Convert a Workflow to a serialization-ready plain dict.

    Steps are sorted by sequence ascending. All UUIDs become strings,
    datetimes are ISO 8601, enums use .value. Optional fields (duration_ms,
    exit_code, workspace) are included as-is (may be None/null).
    """
    return {
        "id": str(workflow.id),
        "name": workflow.name,
        "description": workflow.description,
        "status": workflow.status.value,
        "confidence": workflow.confidence.value,
        "tags": list(workflow.tags),
        "workspace": workflow.workspace,
        "created_at": workflow.created_at.isoformat(),
        "updated_at": workflow.updated_at.isoformat(),
        "steps": [
            {
                "id": str(step.id),
                "sequence": step.sequence,
                "activity_type": step.activity_type.value,
                "intent": step.intent,
                "content": step.content,
                "timestamp": step.timestamp.isoformat(),
                "duration_ms": step.duration_ms,
                "exit_code": step.exit_code,
                "metadata": dict(step.metadata),
            }
            for step in sorted(workflow.steps, key=lambda s: s.sequence)
        ],
        "source_activities": [str(a) for a in workflow.source_activities],
        "metadata": dict(workflow.metadata),
    }
