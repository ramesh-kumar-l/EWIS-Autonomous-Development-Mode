"""Markdown playbook generator for EWIS workflows.

MarkdownPlaybookGenerator renders a Workflow as a structured GitHub-flavored
Markdown document suitable for documentation, wikis, and runbooks. All workflow
metadata, steps, provenance, and additional metadata are captured in a
human-readable layout.
"""

from __future__ import annotations

import json

from ewis.core.interfaces import IPlaybookGenerator
from ewis.core.logging import get_logger
from ewis.core.types import Workflow

_log = get_logger(__name__)

_DIVIDER = "\n---\n\n"


class MarkdownPlaybookGenerator(IPlaybookGenerator):
    """Renders a Workflow as a structured Markdown playbook.

    Output uses GitHub-flavored Markdown with metadata tables, numbered step
    sections, source activity provenance, and an optional JSON metadata block.
    Sections with no content (empty steps, empty source activities, empty
    metadata dict) are either omitted or replaced with a placeholder.
    """

    @property
    def format(self) -> str:
        return "markdown"

    @property
    def extension(self) -> str:
        return "md"

    def generate(self, workflow: Workflow) -> str:
        """Render the workflow as a Markdown document.

        Steps are sorted by sequence. The output is deterministic for identical
        inputs: all ordering is stable and no timestamps or random values are
        introduced beyond what the workflow itself carries.
        """
        _log.debug(
            "playbook_generate_markdown",
            workflow_id=str(workflow.id),
            name=workflow.name,
            step_count=len(workflow.steps),
        )

        parts: list[str] = []

        # ── Title and description ──────────────────────────────────────────
        parts.append(f"# {workflow.name}\n\n")
        parts.append(f"{workflow.description}\n")
        parts.append(_DIVIDER)

        # ── Metadata table ─────────────────────────────────────────────────
        parts.append("## Metadata\n\n")
        tags_str = ", ".join(workflow.tags) if workflow.tags else "—"
        workspace_str = workflow.workspace if workflow.workspace is not None else "—"
        metadata_rows = [
            ("ID", f"`{workflow.id}`"),
            ("Status", workflow.status.value),
            ("Confidence", workflow.confidence.value),
            ("Tags", tags_str),
            ("Workspace", workspace_str),
            ("Created", workflow.created_at.isoformat()),
            ("Updated", workflow.updated_at.isoformat()),
        ]
        parts.append("| Field | Value |\n")
        parts.append("|---|---|\n")
        for field, value in metadata_rows:
            parts.append(f"| {field} | {value} |\n")
        parts.append(_DIVIDER)

        # ── Steps ──────────────────────────────────────────────────────────
        sorted_steps = sorted(workflow.steps, key=lambda s: s.sequence)
        if sorted_steps:
            parts.append(f"## Steps ({len(sorted_steps)} total)\n")
            for step in sorted_steps:
                parts.append(f"\n### Step {step.sequence} — {step.intent}\n\n")
                parts.append(f"**Type:** `{step.activity_type.value}`\n\n")
                parts.append(f"```\n{step.content}\n```\n")
                optional_props: list[tuple[str, str]] = []
                if step.duration_ms is not None:
                    optional_props.append(("Duration", f"{step.duration_ms} ms"))
                if step.exit_code is not None:
                    optional_props.append(("Exit code", str(step.exit_code)))
                if optional_props:
                    parts.append("\n| Property | Value |\n")
                    parts.append("|---|---|\n")
                    for prop, val in optional_props:
                        parts.append(f"| {prop} | {val} |\n")
        else:
            parts.append("## Steps\n\n")
            parts.append("_No steps recorded._\n")

        # ── Source activities ──────────────────────────────────────────────
        if workflow.source_activities:
            parts.append(_DIVIDER)
            parts.append("## Source Activities\n\n")
            for act_id in workflow.source_activities:
                parts.append(f"- `{act_id}`\n")

        # ── Additional metadata ────────────────────────────────────────────
        if workflow.metadata:
            parts.append(_DIVIDER)
            parts.append("## Additional Metadata\n\n")
            parts.append("```json\n")
            parts.append(json.dumps(workflow.metadata, indent=2, default=str))
            parts.append("\n```\n")

        return "".join(parts)
