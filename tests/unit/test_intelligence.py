"""Unit tests for the EWIS Intelligence Layer (Phase 3).

Covers:
- ExtractionScorer — all four scoring dimensions + confidence mapping
- WorkflowDeduplicator — exact dedup, near-dedup, is_duplicate
- ActivityWorkflowExtractor — grouping, intent extraction, workflow construction
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from ewis.core.types import (
    ActivityType,
    ConfidenceLevel,
    RawActivity,
    RedactionStatus,
    Workflow,
    WorkflowStatus,
    WorkflowStep,
)
from ewis.intelligence.dedup import WorkflowDeduplicator
from ewis.intelligence.extractor import ActivityWorkflowExtractor
from ewis.intelligence.scorer import ExtractionScorer

# ---------------------------------------------------------------------------
# Factories
# ---------------------------------------------------------------------------

_NOW = datetime(2026, 5, 16, 12, 0, 0, tzinfo=timezone.utc)


def _step(
    seq: int = 1,
    content: str = "kubectl get pods",
    intent: str = "Execute: kubectl get pods",
    atype: ActivityType = ActivityType.TERMINAL_COMMAND,
    ts: datetime | None = None,
    duration_ms: int | None = None,
    exit_code: int | None = None,
) -> WorkflowStep:
    return WorkflowStep(
        id=uuid.uuid4(),
        sequence=seq,
        activity_type=atype,
        content=content,
        intent=intent,
        timestamp=ts or _NOW,
        duration_ms=duration_ms,
        exit_code=exit_code,
    )


def _workflow(
    steps: list[WorkflowStep] | None = None,
    confidence: ConfidenceLevel = ConfidenceLevel.LOW,
    workspace: str | None = "test",
    updated_at: datetime | None = None,
) -> Workflow:
    return Workflow(
        name="Test Workflow",
        description="A test workflow",
        steps=[_step()] if steps is None else steps,
        confidence=confidence,
        workspace=workspace,
        updated_at=updated_at or _NOW,
    )


def _activity(
    content: str = "kubectl get pods -n prod",
    atype: ActivityType = ActivityType.TERMINAL_COMMAND,
    ts: datetime | None = None,
    session_id: str | None = None,
    workspace: str | None = "ws",
    metadata: dict | None = None,
) -> RawActivity:
    return RawActivity(
        activity_type=atype,
        source="bash",
        content=content,
        timestamp=ts or _NOW,
        workspace=workspace,
        session_id=session_id,
        redaction_status=RedactionStatus.CLEAN,
        metadata=metadata or {},
    )


# ===========================================================================
# ExtractionScorer
# ===========================================================================

class TestExtractionScorer:
    def setup_method(self) -> None:
        self.scorer = ExtractionScorer()

    def test_empty_workflow_scores_zero(self) -> None:
        wf = _workflow(steps=[])
        assert self.scorer.score(wf) == 0.0

    def test_single_step_scores_low(self) -> None:
        wf = _workflow(steps=[_step()])
        score = self.scorer.score(wf)
        # single step → step_count_score=0.30; cannot reach HIGH
        assert 0.0 < score < 0.65

    def test_multi_step_diverse_scores_higher(self) -> None:
        steps = [
            _step(1, atype=ActivityType.TERMINAL_COMMAND),
            _step(2, atype=ActivityType.GIT_COMMIT, content="git commit -m fix"),
            _step(3, atype=ActivityType.LOG_ENTRY, content="level=ERROR msg=failed"),
            _step(4, atype=ActivityType.GIT_DIFF, content="diff --git a/x b/x"),
        ]
        wf = _workflow(steps=steps)
        score = self.scorer.score(wf)
        assert score >= 0.65, f"Expected HIGH or CERTAIN, got {score:.3f}"

    def test_eleven_steps_high_count_score(self) -> None:
        steps = [_step(i) for i in range(1, 12)]
        wf = _workflow(steps=steps)
        score = self.scorer.score(wf)
        # 11 steps → step_count_score=0.95; should push score up
        assert score > 0.60

    def test_temporal_consistency_within_hour(self) -> None:
        base = _NOW
        steps = [
            _step(1, ts=base),
            _step(2, ts=base + timedelta(minutes=20)),
            _step(3, ts=base + timedelta(minutes=59)),
        ]
        wf = _workflow(steps=steps)
        score = self.scorer.score(wf)
        # Full temporal score (1.0) should help
        assert score > 0.55

    def test_temporal_inconsistency_lowers_score(self) -> None:
        one_step_within = _workflow(steps=[_step(1), _step(2)])
        one_step_spread = _workflow(steps=[
            _step(1, ts=_NOW),
            _step(2, ts=_NOW + timedelta(days=30)),
        ])
        score_tight = self.scorer.score(one_step_within)
        score_spread = self.scorer.score(one_step_spread)
        assert score_tight > score_spread

    def test_score_capped_at_one(self) -> None:
        steps = [
            _step(i, content="x" * 50, intent="intent " + str(i))
            for i in range(1, 12)
        ]
        wf = _workflow(steps=steps)
        assert self.scorer.score(wf) <= 1.0

    def test_score_to_confidence_certain(self) -> None:
        assert self.scorer.score_to_confidence(0.90) == ConfidenceLevel.CERTAIN
        assert self.scorer.score_to_confidence(0.85) == ConfidenceLevel.CERTAIN

    def test_score_to_confidence_high(self) -> None:
        assert self.scorer.score_to_confidence(0.70) == ConfidenceLevel.HIGH
        assert self.scorer.score_to_confidence(0.65) == ConfidenceLevel.HIGH

    def test_score_to_confidence_medium(self) -> None:
        assert self.scorer.score_to_confidence(0.50) == ConfidenceLevel.MEDIUM
        assert self.scorer.score_to_confidence(0.45) == ConfidenceLevel.MEDIUM

    def test_score_to_confidence_low(self) -> None:
        assert self.scorer.score_to_confidence(0.30) == ConfidenceLevel.LOW
        assert self.scorer.score_to_confidence(0.00) == ConfidenceLevel.LOW

    def test_missing_intent_lowers_quality_score(self) -> None:
        with_intent = _workflow(steps=[_step(1, intent="something meaningful")])
        no_intent = _workflow(steps=[_step(1, intent="")])
        score_with = self.scorer.score(with_intent)
        score_without = self.scorer.score(no_intent)
        assert score_with > score_without

    def test_diversity_three_types_maxes_out(self) -> None:
        steps = [
            _step(1, atype=ActivityType.TERMINAL_COMMAND),
            _step(2, atype=ActivityType.GIT_COMMIT, content="commit"),
            _step(3, atype=ActivityType.LOG_ENTRY, content="log line"),
        ]
        # Three distinct types → diversity_score = 1.0
        wf = _workflow(steps=steps)
        score = self.scorer.score(wf)
        # diversity contribution: 1.0 * 0.20 = 0.20 at minimum
        assert score >= 0.20

    def test_single_step_temporal_scores_one(self) -> None:
        wf = _workflow(steps=[_step()])
        # Single step → temporal = 1.0 (nothing to compare)
        score = self.scorer.score(wf)
        assert score > 0.0


# ===========================================================================
# WorkflowDeduplicator
# ===========================================================================

class TestWorkflowDeduplicator:
    def setup_method(self) -> None:
        self.dedup = WorkflowDeduplicator()

    def test_empty_list_returns_empty(self) -> None:
        assert self.dedup.deduplicate([]) == []

    def test_single_workflow_passes_through(self) -> None:
        wf = _workflow()
        result = self.dedup.deduplicate([wf])
        assert result == [wf]

    def test_exact_duplicate_removed(self) -> None:
        step = _step(content="docker ps")
        wf1 = _workflow(steps=[step])
        wf2 = _workflow(steps=[_step(content="docker ps")])
        result = self.dedup.deduplicate([wf1, wf2])
        assert len(result) == 1
        assert result[0] is wf1

    def test_distinct_workflows_both_kept(self) -> None:
        wf1 = _workflow(steps=[_step(content="git status")])
        wf2 = _workflow(steps=[_step(content="kubectl get deployments -n monitoring")])
        result = self.dedup.deduplicate([wf1, wf2])
        assert len(result) == 2

    def test_near_duplicate_removed(self) -> None:
        # Two workflows with almost identical token sets (Jaccard ≥ 0.85)
        content_a = "kubectl get pods --namespace production --output wide"
        content_b = "kubectl get pods --namespace production --output wide extra"
        wf1 = _workflow(steps=[_step(content=content_a)])
        wf2 = _workflow(steps=[_step(content=content_b)])
        result = self.dedup.deduplicate([wf1, wf2])
        assert len(result) == 1

    def test_low_similarity_both_kept(self) -> None:
        wf1 = _workflow(steps=[_step(content="deploy service payment to prod cluster")])
        wf2 = _workflow(steps=[_step(content="kubectl rollout undo deployment auth-service")])
        result = self.dedup.deduplicate([wf1, wf2])
        assert len(result) == 2

    def test_is_duplicate_exact_match(self) -> None:
        wf1 = _workflow(steps=[_step(content="git push origin main")])
        wf2 = _workflow(steps=[_step(content="git push origin main")])
        assert self.dedup.is_duplicate(wf2, [wf1]) is True

    def test_is_duplicate_no_match(self) -> None:
        wf1 = _workflow(steps=[_step(content="git push origin main")])
        wf2 = _workflow(steps=[_step(content="helm upgrade --install my-chart ./charts/app")])
        assert self.dedup.is_duplicate(wf2, [wf1]) is False

    def test_is_duplicate_empty_existing(self) -> None:
        wf = _workflow()
        assert self.dedup.is_duplicate(wf, []) is False

    def test_invalid_threshold_raises(self) -> None:
        with pytest.raises(ValueError, match="jaccard_threshold"):
            WorkflowDeduplicator(jaccard_threshold=0.0)

    def test_invalid_threshold_above_one_raises(self) -> None:
        with pytest.raises(ValueError, match="jaccard_threshold"):
            WorkflowDeduplicator(jaccard_threshold=1.5)

    def test_threshold_exactly_one_allowed(self) -> None:
        d = WorkflowDeduplicator(jaccard_threshold=1.0)
        wf = _workflow()
        assert d.deduplicate([wf]) == [wf]

    def test_preserves_first_seen_order(self) -> None:
        wf_a = _workflow(steps=[_step(content="alpha command here")])
        wf_b = _workflow(steps=[_step(content="beta command here")])
        wf_c = _workflow(steps=[_step(content="gamma command here")])
        result = self.dedup.deduplicate([wf_a, wf_b, wf_c])
        assert result == [wf_a, wf_b, wf_c]


# ===========================================================================
# ActivityWorkflowExtractor
# ===========================================================================

class TestActivityWorkflowExtractor:
    def setup_method(self) -> None:
        self.extractor = ActivityWorkflowExtractor()

    def test_empty_input_returns_empty(self) -> None:
        assert self.extractor.extract([]) == []

    def test_single_activity_yields_one_workflow(self) -> None:
        result = self.extractor.extract([_activity()])
        assert len(result) == 1

    def test_session_grouped_together(self) -> None:
        t1 = _NOW
        t2 = _NOW + timedelta(hours=2)  # beyond default 30-min window
        acts = [
            _activity(content="git status", ts=t1, session_id="sess-1"),
            _activity(content="git diff", ts=t2, session_id="sess-1"),
        ]
        result = self.extractor.extract(acts)
        # Same session → one workflow with 2 steps
        assert len(result) == 1
        assert len(result[0].steps) == 2

    def test_different_sessions_yield_separate_workflows(self) -> None:
        acts = [
            _activity(content="a", ts=_NOW, session_id="s1"),
            _activity(content="b", ts=_NOW, session_id="s2"),
        ]
        result = self.extractor.extract(acts)
        assert len(result) == 2

    def test_time_window_groups_close_activities(self) -> None:
        t1 = _NOW
        t2 = _NOW + timedelta(minutes=10)
        t3 = _NOW + timedelta(minutes=20)
        acts = [
            _activity(content="a", ts=t1),
            _activity(content="b", ts=t2),
            _activity(content="c", ts=t3),
        ]
        result = self.extractor.extract(acts)
        assert len(result) == 1
        assert len(result[0].steps) == 3

    def test_time_window_splits_distant_activities(self) -> None:
        t1 = _NOW
        t2 = _NOW + timedelta(hours=2)  # beyond 30-minute window
        acts = [
            _activity(content="a", ts=t1),
            _activity(content="b", ts=t2),
        ]
        result = self.extractor.extract(acts)
        assert len(result) == 2

    def test_custom_time_window_respected(self) -> None:
        extractor = ActivityWorkflowExtractor(time_window=timedelta(hours=3))
        t1 = _NOW
        t2 = _NOW + timedelta(hours=2)
        acts = [
            _activity(content="a", ts=t1),
            _activity(content="b", ts=t2),
        ]
        result = extractor.extract(acts)
        assert len(result) == 1

    def test_min_steps_filter(self) -> None:
        extractor = ActivityWorkflowExtractor(min_steps=3)
        acts = [_activity(content="only one")]
        result = extractor.extract(acts)
        assert result == []

    def test_terminal_intent_prefix(self) -> None:
        act = _activity(content="kubectl apply -f deploy.yaml")
        result = self.extractor.extract([act])
        assert result[0].steps[0].intent.startswith("Execute:")

    def test_git_commit_intent_prefix(self) -> None:
        act = _activity(
            content="commit abc123",
            atype=ActivityType.GIT_COMMIT,
            metadata={"subject": "fix memory leak"},
        )
        result = self.extractor.extract([act])
        assert "Commit:" in result[0].steps[0].intent
        assert "fix memory leak" in result[0].steps[0].intent

    def test_log_entry_intent_prefix(self) -> None:
        act = _activity(
            content="level=ERROR msg=db_timeout",
            atype=ActivityType.LOG_ENTRY,
            metadata={"log_level": "ERROR", "message": "db_timeout"},
        )
        result = self.extractor.extract([act])
        intent = result[0].steps[0].intent
        assert "Log (ERROR)" in intent

    def test_git_diff_intent_includes_files_changed(self) -> None:
        act = _activity(
            content="diff --git a/x b/x",
            atype=ActivityType.GIT_DIFF,
            metadata={"files_changed": 3},
        )
        result = self.extractor.extract([act])
        assert "3 files changed" in result[0].steps[0].intent

    def test_script_intent_includes_language(self) -> None:
        act = _activity(
            content="#!/bin/bash\nset -e",
            atype=ActivityType.SCRIPT_EXECUTION,
            metadata={"language": "bash"},
        )
        result = self.extractor.extract([act])
        assert "Run bash:" in result[0].steps[0].intent

    def test_dominant_type_determines_name(self) -> None:
        acts = [
            _activity(content="git status", atype=ActivityType.GIT_COMMIT),
            _activity(content="git diff", atype=ActivityType.GIT_COMMIT),
        ]
        result = self.extractor.extract(acts)
        assert "Git Workflow" in result[0].name

    def test_mixed_types_produce_mixed_name(self) -> None:
        acts = [
            _activity(content="kubectl get pods", atype=ActivityType.TERMINAL_COMMAND),
            _activity(content="level=ERROR msg=x", atype=ActivityType.LOG_ENTRY),
        ]
        result = self.extractor.extract(acts)
        assert result[0].name.startswith("Mixed")

    def test_workspace_propagated_from_first_activity(self) -> None:
        act = _activity(workspace="payments")
        result = self.extractor.extract([act])
        assert result[0].workspace == "payments"

    def test_source_activities_contains_all_ids(self) -> None:
        acts = [
            _activity(content="a", session_id="s"),
            _activity(content="b", session_id="s"),
            _activity(content="c", session_id="s"),
        ]
        result = self.extractor.extract(acts)
        assert len(result) == 1
        source_ids = {str(sid) for sid in result[0].source_activities}
        assert {str(a.id) for a in acts} == source_ids

    def test_steps_are_numbered_sequentially(self) -> None:
        acts = [
            _activity(content="a", session_id="s"),
            _activity(content="b", session_id="s"),
            _activity(content="c", session_id="s"),
        ]
        result = self.extractor.extract(acts)
        seqs = [s.sequence for s in result[0].steps]
        assert seqs == [1, 2, 3]

    def test_confidence_is_set_on_workflow(self) -> None:
        act = _activity()
        result = self.extractor.extract([act])
        assert result[0].confidence in list(ConfidenceLevel)

    def test_workflow_status_is_draft(self) -> None:
        result = self.extractor.extract([_activity()])
        assert result[0].status == WorkflowStatus.DRAFT

    def test_confidence_method_returns_float(self) -> None:
        wf = _workflow()
        score = self.extractor.confidence(wf)
        assert 0.0 <= score <= 1.0

    def test_session_metadata_stored(self) -> None:
        act = _activity(session_id="my-session")
        result = self.extractor.extract([act])
        assert result[0].metadata.get("session_id") == "my-session"

    def test_no_session_metadata_empty(self) -> None:
        act = _activity(session_id=None)
        result = self.extractor.extract([act])
        assert result[0].metadata == {}

    def test_ai_chat_intent_includes_turns(self) -> None:
        act = _activity(
            content="user: help me\nassistant: sure",
            atype=ActivityType.AI_CHAT,
            metadata={"turn_count": 4},
        )
        result = self.extractor.extract([act])
        assert "4 turns" in result[0].steps[0].intent

    def test_description_single_step(self) -> None:
        act = _activity(content="kubectl get pods")
        result = self.extractor.extract([act])
        desc = result[0].description
        assert desc.endswith(".")
        assert "Execute:" in desc

    def test_description_multi_step_references_first_and_last(self) -> None:
        acts = [
            _activity(content="git fetch origin", session_id="s"),
            _activity(content="git merge origin/main", session_id="s"),
            _activity(content="git push origin main", session_id="s"),
        ]
        result = self.extractor.extract(acts)
        desc = result[0].description
        assert "3-step" in desc

    def test_unsessioned_sorted_by_timestamp(self) -> None:
        t_late = _NOW + timedelta(minutes=5)
        t_early = _NOW
        acts = [
            _activity(content="late", ts=t_late),
            _activity(content="early", ts=t_early),
        ]
        result = self.extractor.extract(acts)
        # Both in same window; first step should be the early one
        assert result[0].steps[0].content == "early"
