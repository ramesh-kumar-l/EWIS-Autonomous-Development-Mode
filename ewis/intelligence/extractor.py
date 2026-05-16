"""Activity-to-workflow extraction for the EWIS intelligence layer.

``ActivityWorkflowExtractor`` groups ``RawActivity`` objects into structured
``Workflow`` objects using two strategies:

1. **Session-based grouping** — activities sharing a ``session_id`` are
   placed into the same workflow, regardless of time span.

2. **Time-window grouping** — activities without a ``session_id`` are
   grouped into rolling windows (default: 30 minutes). A new window
   starts whenever the gap between consecutive activities exceeds the
   window size.

Each group becomes one ``Workflow`` in ``DRAFT`` status. Confidence is
assigned by ``ExtractionScorer`` and encoded as a ``ConfidenceLevel``.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID, uuid4

from ewis.core.interfaces import IWorkflowExtractor
from ewis.core.logging import get_logger
from ewis.core.types import (
    ActivityType,
    ConfidenceLevel,
    RawActivity,
    Workflow,
    WorkflowStatus,
    WorkflowStep,
)
from ewis.intelligence.scorer import ExtractionScorer

_log = get_logger(__name__)

_DEFAULT_TIME_WINDOW: timedelta = timedelta(minutes=30)

_TYPE_LABELS: dict[ActivityType, str] = {
    ActivityType.TERMINAL_COMMAND: "Terminal Session",
    ActivityType.LOG_ENTRY: "Log Analysis",
    ActivityType.SCRIPT_EXECUTION: "Script Execution",
    ActivityType.AI_CHAT: "AI Interaction",
    ActivityType.GIT_COMMIT: "Git Workflow",
    ActivityType.GIT_DIFF: "Code Review",
    ActivityType.FILE_CHANGE: "File Modification",
    ActivityType.ERROR_TRACE: "Error Investigation",
    ActivityType.BUILD_OUTPUT: "Build Process",
    ActivityType.TEST_RUN: "Test Execution",
    ActivityType.DEPLOY_EVENT: "Deployment",
}


class ActivityWorkflowExtractor(IWorkflowExtractor):
    """Extract Workflow objects from sequences of RawActivity objects.

    Parameters
    ----------
    time_window:
        Maximum gap between consecutive activities that still belong to
        the same time-window group. Default: 30 minutes.
    min_steps:
        Minimum number of activities required to produce a workflow.
        Groups smaller than this are discarded. Default: 1.
    """

    def __init__(
        self,
        time_window: timedelta = _DEFAULT_TIME_WINDOW,
        min_steps: int = 1,
    ) -> None:
        self._time_window = time_window
        self._min_steps = max(min_steps, 1)
        self._scorer = ExtractionScorer()

    # ------------------------------------------------------------------
    # IWorkflowExtractor
    # ------------------------------------------------------------------

    def extract(self, activities: list[RawActivity]) -> list[Workflow]:
        """Group activities into workflows and return them.

        Returns an empty list when the input is empty or all groups fall
        below ``min_steps``.
        """
        if not activities:
            return []

        groups = self._group_activities(activities)
        workflows: list[Workflow] = []

        for group in groups:
            if len(group) < self._min_steps:
                continue
            workflow = self._build_workflow(group)
            if workflow is not None:
                workflows.append(workflow)

        _log.info(
            "workflows_extracted",
            activity_count=len(activities),
            workflow_count=len(workflows),
        )
        return workflows

    def confidence(self, workflow: Workflow) -> float:
        """Return extraction confidence in [0.0, 1.0] for a workflow."""
        return self._scorer.score(workflow)

    # ------------------------------------------------------------------
    # Grouping
    # ------------------------------------------------------------------

    def _group_activities(
        self, activities: list[RawActivity]
    ) -> list[list[RawActivity]]:
        sessioned: dict[str, list[RawActivity]] = defaultdict(list)
        unsessioned: list[RawActivity] = []

        for act in activities:
            if act.session_id:
                sessioned[act.session_id].append(act)
            else:
                unsessioned.append(act)

        groups: list[list[RawActivity]] = []

        for session_acts in sessioned.values():
            groups.append(sorted(session_acts, key=lambda a: _utc(a.timestamp)))

        if unsessioned:
            unsessioned.sort(key=lambda a: _utc(a.timestamp))
            groups.extend(self._time_window_groups(unsessioned))

        return groups

    def _time_window_groups(
        self, activities: list[RawActivity]
    ) -> list[list[RawActivity]]:
        """Partition time-sorted activities into rolling windows."""
        if not activities:
            return []

        groups: list[list[RawActivity]] = []
        current: list[RawActivity] = [activities[0]]
        window_start = _utc(activities[0].timestamp)

        for act in activities[1:]:
            ts = _utc(act.timestamp)
            if ts - window_start <= self._time_window:
                current.append(act)
            else:
                groups.append(current)
                current = [act]
                window_start = ts

        groups.append(current)
        return groups

    # ------------------------------------------------------------------
    # Workflow construction
    # ------------------------------------------------------------------

    def _build_workflow(self, activities: list[RawActivity]) -> Workflow | None:
        if not activities:
            return None

        steps: list[WorkflowStep] = [
            WorkflowStep(
                id=uuid4(),
                sequence=seq,
                activity_type=act.activity_type,
                content=act.content,
                intent=self._extract_intent(act),
                timestamp=act.timestamp,
                duration_ms=act.metadata.get("duration_ms"),
                exit_code=act.metadata.get("exit_code"),
                metadata=dict(act.metadata),
            )
            for seq, act in enumerate(activities, start=1)
        ]

        workspace = activities[0].workspace
        session_id = activities[0].session_id
        source_ids: list[UUID] = [act.id for act in activities]

        draft = Workflow(
            name=self._derive_name(activities),
            description=self._derive_description(steps),
            steps=steps,
            status=WorkflowStatus.DRAFT,
            confidence=ConfidenceLevel.LOW,
            workspace=workspace,
            source_activities=source_ids,
            metadata={"session_id": session_id} if session_id else {},
        )

        score = self._scorer.score(draft)
        confidence = self._scorer.score_to_confidence(score)
        workflow = draft.model_copy(update={"confidence": confidence})

        _log.debug(
            "workflow_built",
            workflow_id=str(workflow.id),
            name=workflow.name,
            steps=len(steps),
            confidence=confidence.value,
            score=round(score, 3),
        )
        return workflow

    # ------------------------------------------------------------------
    # Intent + naming helpers
    # ------------------------------------------------------------------

    def _extract_intent(self, activity: RawActivity) -> str:
        meta = activity.metadata
        preview = activity.content[:80].strip()
        atype = activity.activity_type

        if atype == ActivityType.TERMINAL_COMMAND:
            return f"Execute: {preview}"
        if atype == ActivityType.LOG_ENTRY:
            level = meta.get("log_level", "INFO")
            msg = str(meta.get("message") or preview)[:60]
            return f"Log ({level}): {msg}"
        if atype == ActivityType.GIT_COMMIT:
            subject = str(meta.get("subject") or preview)[:60]
            return f"Commit: {subject}"
        if atype == ActivityType.GIT_DIFF:
            files = meta.get("files_changed", "?")
            return f"Review diff: {files} files changed"
        if atype == ActivityType.SCRIPT_EXECUTION:
            lang = meta.get("language", "script")
            return f"Run {lang}: {preview[:40]}"
        if atype == ActivityType.AI_CHAT:
            turns = meta.get("turn_count", "?")
            return f"AI interaction ({turns} turns): {preview[:40]}"
        if atype == ActivityType.ERROR_TRACE:
            return f"Error: {preview[:60]}"
        if atype == ActivityType.BUILD_OUTPUT:
            return f"Build: {preview[:60]}"
        if atype == ActivityType.TEST_RUN:
            return f"Test: {preview[:60]}"
        if atype == ActivityType.DEPLOY_EVENT:
            return f"Deploy: {preview[:60]}"
        # FILE_CHANGE and any future types
        return f"Activity ({atype.value}): {preview[:60]}"

    def _derive_name(self, activities: list[RawActivity]) -> str:
        type_counts: dict[ActivityType, int] = defaultdict(int)
        for act in activities:
            type_counts[act.activity_type] += 1
        dominant = max(type_counts, key=lambda t: type_counts[t])
        label = _TYPE_LABELS.get(dominant, "Engineering Session")
        if len(type_counts) > 1:
            return f"Mixed {label}"
        return label

    def _derive_description(self, steps: list[WorkflowStep]) -> str:
        if not steps:
            return "Extracted workflow with no steps."
        first = steps[0].intent
        last = steps[-1].intent
        count = len(steps)
        if count == 1:
            return f"{first}."
        return (
            f"{count}-step workflow starting with '{first}' "
            f"and ending with '{last}'."
        )


def _utc(ts: datetime) -> datetime:
    return ts if ts.tzinfo is not None else ts.replace(tzinfo=timezone.utc)
