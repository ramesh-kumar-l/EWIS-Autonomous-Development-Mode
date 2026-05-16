"""Workflow intelligence — extraction, grouping, deduplication, ranking.

Public API::

    from ewis.intelligence import ActivityWorkflowExtractor, WorkflowDeduplicator, ExtractionScorer

    scorer = ExtractionScorer()
    dedup = WorkflowDeduplicator()
    extractor = ActivityWorkflowExtractor()

    workflows = extractor.extract(activities)
    workflows = dedup.deduplicate(workflows)
"""

from ewis.intelligence.dedup import WorkflowDeduplicator
from ewis.intelligence.extractor import ActivityWorkflowExtractor
from ewis.intelligence.scorer import ExtractionScorer

__all__ = [
    "ActivityWorkflowExtractor",
    "WorkflowDeduplicator",
    "ExtractionScorer",
]
