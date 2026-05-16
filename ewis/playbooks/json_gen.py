"""JSON playbook generator for EWIS workflows.

JSONPlaybookGenerator renders a Workflow as a pretty-printed JSON document
suitable for REST APIs, tooling integrations, and structured data pipelines.
Output is always valid UTF-8 JSON and deterministic for identical inputs.
"""

from __future__ import annotations

import json

from ewis.core.interfaces import IPlaybookGenerator
from ewis.core.logging import get_logger
from ewis.core.types import Workflow
from ewis.playbooks._serialization import workflow_to_dict

_log = get_logger(__name__)


class JSONPlaybookGenerator(IPlaybookGenerator):
    """Renders a Workflow as a pretty-printed JSON document.

    All UUIDs and datetimes are serialized as strings. None values appear
    as JSON null. Output uses 2-space indentation and preserves full Unicode
    without ASCII escaping.
    """

    @property
    def format(self) -> str:
        return "json"

    @property
    def extension(self) -> str:
        return "json"

    def generate(self, workflow: Workflow) -> str:
        """Render the workflow as an indented JSON document.

        Steps are sorted by sequence. The output is deterministic for identical
        workflow inputs and always parseable by json.loads().
        """
        _log.debug(
            "playbook_generate_json",
            workflow_id=str(workflow.id),
            name=workflow.name,
            step_count=len(workflow.steps),
        )
        data = workflow_to_dict(workflow)
        return json.dumps(data, indent=2, ensure_ascii=False)
