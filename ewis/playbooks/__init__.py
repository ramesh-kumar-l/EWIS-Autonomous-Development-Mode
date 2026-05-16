"""Playbook generation — markdown, YAML, and JSON output formats.

Public API::

    from ewis.playbooks import (
        MarkdownPlaybookGenerator,
        YAMLPlaybookGenerator,
        JSONPlaybookGenerator,
    )

    md_gen = MarkdownPlaybookGenerator()
    playbook = md_gen.generate(workflow)

All generators implement IPlaybookGenerator and produce deterministic,
local-only output. No network calls are made during generation.
"""

from ewis.playbooks.json_gen import JSONPlaybookGenerator
from ewis.playbooks.markdown import MarkdownPlaybookGenerator
from ewis.playbooks.yaml_gen import YAMLPlaybookGenerator

__all__ = [
    "JSONPlaybookGenerator",
    "MarkdownPlaybookGenerator",
    "YAMLPlaybookGenerator",
]
