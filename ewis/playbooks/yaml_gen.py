"""YAML playbook generator for EWIS workflows.

YAMLPlaybookGenerator renders a Workflow as a structured YAML document
suitable for automation, GitOps pipelines, and configuration management.
Output is machine-readable, human-friendly, and deterministic.
"""

from __future__ import annotations

import yaml

from ewis.core.interfaces import IPlaybookGenerator
from ewis.core.logging import get_logger
from ewis.core.types import Workflow
from ewis.playbooks._serialization import workflow_to_dict

_log = get_logger(__name__)


class YAMLPlaybookGenerator(IPlaybookGenerator):
    """Renders a Workflow as a YAML playbook document.

    Uses PyYAML block style (no flow collections). All UUIDs and datetimes
    are plain strings. Field order follows the canonical workflow layout
    (sort_keys=False preserves insertion order from workflow_to_dict).
    """

    @property
    def format(self) -> str:
        return "yaml"

    @property
    def extension(self) -> str:
        return "yaml"

    def generate(self, workflow: Workflow) -> str:
        """Render the workflow as a single YAML document.

        Steps are sorted by sequence. Output is deterministic for identical
        workflow inputs. None values appear as YAML null.
        """
        _log.debug(
            "playbook_generate_yaml",
            workflow_id=str(workflow.id),
            name=workflow.name,
            step_count=len(workflow.steps),
        )
        data = workflow_to_dict(workflow)
        return yaml.dump(
            data,
            default_flow_style=False,
            allow_unicode=True,
            sort_keys=False,
        )
