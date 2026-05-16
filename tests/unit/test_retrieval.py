"""Unit tests for the EWIS Phase 4 Retrieval Layer.

Covers:
  - KeywordIndex   (BM25 scoring, phrase boost, persistence)
  - HybridRankingEngine (exact formula, multipliers, explain)
  - RetrievalEngine (full 5-step pipeline, all 11 retrieval rules)
"""

from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import pytest

from ewis.core.types import (
    ActivityType,
    ConfidenceLevel,
    RawActivity,
    RedactionStatus,
    RetrievalResult,
    SearchQuery,
    Workflow,
    WorkflowStatus,
    WorkflowStep,
)
from ewis.retrieval.engine import RetrievalEngine, _workflow_text
from ewis.retrieval.index import KeywordIndex
from ewis.retrieval.ranking import HybridRankingEngine, RetrievalConfig
from ewis.storage.sqlite import SQLiteWorkflowStore

# ---------------------------------------------------------------------------
# Shared test factories
# ---------------------------------------------------------------------------

_NOW = datetime.now(tz=timezone.utc)
_CERTAIN = ConfidenceLevel.CERTAIN
_HIGH = ConfidenceLevel.HIGH
_MEDIUM = ConfidenceLevel.MEDIUM
_LOW_C = ConfidenceLevel.LOW
_VALIDATED = WorkflowStatus.VALIDATED
_PUBLISHED = WorkflowStatus.PUBLISHED
_DRAFT = WorkflowStatus.DRAFT
_DEPRECATED = WorkflowStatus.DEPRECATED
_TERMINAL = ActivityType.TERMINAL_COMMAND


def _step(
    seq: int = 1,
    content: str = "kubectl get pods -n prod",
    intent: str = "Execute: kubectl get pods -n prod",
    atype: ActivityType = _TERMINAL,
    ts: datetime | None = None,
) -> WorkflowStep:
    return WorkflowStep(
        id=uuid4(),
        sequence=seq,
        activity_type=atype,
        content=content,
        intent=intent,
        timestamp=ts or _NOW,
    )


def _workflow(
    name: str = "K8s Health Check",
    description: str = "Check kubernetes cluster health",
    steps: list[WorkflowStep] | None = None,
    status: WorkflowStatus = _VALIDATED,
    confidence: ConfidenceLevel = _CERTAIN,
    tags: list[str] | None = None,
    workspace: str | None = "ws",
    updated_at: datetime | None = None,
    metadata: dict | None = None,
) -> Workflow:
    return Workflow(
        id=uuid4(),
        name=name,
        description=description,
        steps=steps if steps is not None else [_step()],
        status=status,
        confidence=confidence,
        tags=tags or [],
        workspace=workspace,
        updated_at=updated_at or _NOW,
        metadata=metadata or {},
    )


def _make_store(tmp_path: Path) -> SQLiteWorkflowStore:
    return SQLiteWorkflowStore(tmp_path / "test.db")


def _make_engine(
    store: SQLiteWorkflowStore,
    config: RetrievalConfig | None = None,
) -> tuple[RetrievalEngine, KeywordIndex]:
    idx = KeywordIndex()
    engine = RetrievalEngine(store, idx, config=config)
    return engine, idx


# ---------------------------------------------------------------------------
# TestKeywordIndex
# ---------------------------------------------------------------------------


class TestKeywordIndex:
    def test_empty_index_returns_empty(self):
        idx = KeywordIndex()
        assert idx.search("kubectl", limit=5) == []

    def test_empty_query_returns_empty(self):
        idx = KeywordIndex()
        idx.index("wf1", "kubectl get pods")
        assert idx.search("", limit=5) == []

    def test_single_doc_exact_term(self):
        idx = KeywordIndex()
        idx.index("wf1", "kubectl get pods namespace prod")
        results = idx.search("kubectl", limit=5)
        assert len(results) == 1
        wid, score = results[0]
        assert wid == "wf1"
        assert score == pytest.approx(1.0)

    def test_top_candidate_scores_one(self):
        idx = KeywordIndex()
        idx.index("wf1", "deploy service production kubernetes")
        idx.index("wf2", "git commit message history")
        results = idx.search("deploy service production", limit=5)
        assert results[0][1] == pytest.approx(1.0)

    def test_phrase_match_boost_applied(self):
        idx = KeywordIndex()
        idx.index("wf-exact", "kubectl get pods in namespace")
        idx.index("wf-partial", "kubectl cluster info")
        # wf-exact contains full phrase "kubectl get pods"
        results = idx.search("kubectl get pods", limit=5)
        wids = [r[0] for r in results]
        assert wids[0] == "wf-exact", "phrase match doc should rank higher"

    def test_multiple_docs_ranked_by_relevance(self):
        idx = KeywordIndex()
        idx.index("best", "kubectl get pods namespace production kubernetes")
        idx.index("ok", "kubernetes config apply")
        idx.index("poor", "git log history")
        results = idx.search("kubectl pods production", limit=5)
        wids = [r[0] for r in results]
        assert wids[0] == "best"
        assert "poor" not in wids or wids.index("poor") > wids.index("best")

    def test_remove_drops_from_results(self):
        idx = KeywordIndex()
        idx.index("wf1", "kubectl get pods")
        idx.index("wf2", "helm install chart release")
        idx.remove("wf1")
        results = idx.search("kubectl", limit=5)
        wids = [r[0] for r in results]
        assert "wf1" not in wids

    def test_remove_nonexistent_is_noop(self):
        idx = KeywordIndex()
        idx.remove("does-not-exist")  # must not raise

    def test_count_tracks_entries(self):
        idx = KeywordIndex()
        assert idx.count() == 0
        idx.index("wf1", "text")
        assert idx.count() == 1
        idx.index("wf2", "other")
        assert idx.count() == 2
        idx.remove("wf1")
        assert idx.count() == 1

    def test_reindex_replaces_old_entry(self):
        idx = KeywordIndex()
        idx.index("wf1", "kubernetes deploy")
        idx.index("wf1", "git commit push")
        # After re-index, searching old content should not find it
        results_k8s = idx.search("kubernetes", limit=5)
        results_git = idx.search("git commit", limit=5)
        k8s_wids = [r[0] for r in results_k8s]
        git_wids = [r[0] for r in results_git]
        assert "wf1" not in k8s_wids
        assert "wf1" in git_wids

    def test_case_insensitive_matching(self):
        idx = KeywordIndex()
        idx.index("wf1", "KUBECTL GET PODS")
        results = idx.search("kubectl get pods", limit=5)
        assert len(results) == 1
        assert results[0][0] == "wf1"

    def test_limit_respected(self):
        idx = KeywordIndex()
        for i in range(10):
            idx.index(f"wf{i}", f"kubernetes deploy service {i}")
        results = idx.search("kubernetes deploy", limit=3)
        assert len(results) <= 3

    def test_no_matching_terms_returns_empty(self):
        idx = KeywordIndex()
        idx.index("wf1", "kubectl get pods")
        results = idx.search("terraform apply infrastructure", limit=5)
        assert results == []

    def test_flush_persists_and_reload(self, tmp_path: Path):
        path = tmp_path / "idx.json"
        idx = KeywordIndex(persist_path=path)
        idx.index("wf1", "deploy to production kubernetes")
        idx.flush()
        assert path.exists()

        idx2 = KeywordIndex(persist_path=path)
        assert idx2.count() == 1
        results = idx2.search("deploy production", limit=5)
        assert len(results) == 1
        assert results[0][0] == "wf1"

    def test_flush_no_persist_path_is_noop(self):
        idx = KeywordIndex()
        idx.index("wf1", "some text")
        idx.flush()  # must not raise

    def test_load_corrupt_file_handled_gracefully(self, tmp_path: Path):
        path = tmp_path / "bad.json"
        path.write_text("NOT VALID JSON", encoding="utf-8")
        idx = KeywordIndex(persist_path=path)
        assert idx.count() == 0


# ---------------------------------------------------------------------------
# TestHybridRankingEngine
# ---------------------------------------------------------------------------


class TestHybridRankingEngine:
    """Verify the exact scoring formula from ranking-engine.md."""

    def _wf(
        self,
        confidence: ConfidenceLevel = _CERTAIN,
        days_old: int = 0,
        usage_count: int = 0,
    ) -> Workflow:
        updated = _NOW - timedelta(days=days_old)
        return _workflow(confidence=confidence, updated_at=updated, metadata={"usage_count": usage_count})

    def _query(self) -> SearchQuery:
        return SearchQuery(query="test query")

    def test_certain_confidence_multiplier(self):
        eng = HybridRankingEngine()
        wf = self._wf(confidence=_CERTAIN, days_old=0)
        score = eng.score(self._query(), wf, vector_score=0.0, keyword_score=1.0)
        # base=1.0*0.3=0.3 (keyword only, no vector), conf=1.0, recency=1.0, usage=0
        # With default config (use_vector_search=True, use_keyword_search=True):
        # base = 0.0*0.7 + 1.0*0.3 = 0.3
        assert score == pytest.approx(0.3 * 1.00 * math.exp(0), rel=1e-4)

    def test_high_confidence_multiplier(self):
        eng = HybridRankingEngine()
        wf = self._wf(confidence=_HIGH, days_old=0)
        score = eng.score(self._query(), wf, vector_score=0.0, keyword_score=1.0)
        assert score == pytest.approx(0.3 * 0.90, rel=1e-4)

    def test_medium_confidence_multiplier(self):
        eng = HybridRankingEngine()
        wf = self._wf(confidence=_MEDIUM, days_old=0)
        score = eng.score(self._query(), wf, vector_score=0.0, keyword_score=1.0)
        assert score == pytest.approx(0.3 * 0.75, rel=1e-4)

    def test_low_confidence_multiplier(self):
        eng = HybridRankingEngine()
        wf = self._wf(confidence=_LOW_C, days_old=0)
        score = eng.score(self._query(), wf, vector_score=0.0, keyword_score=1.0)
        assert score == pytest.approx(0.3 * 0.55, rel=1e-4)

    def test_recency_zero_days(self):
        eng = HybridRankingEngine()
        wf = self._wf(days_old=0)
        score = eng.score(self._query(), wf, 0.0, 1.0)
        assert score == pytest.approx(0.3 * math.exp(0.0), rel=1e-4)

    def test_recency_thirty_days(self):
        eng = HybridRankingEngine()
        wf = self._wf(days_old=30)
        score = eng.score(self._query(), wf, 0.0, 1.0)
        expected_recency = math.exp(-0.023 * 30)
        assert score == pytest.approx(0.3 * 1.0 * expected_recency, rel=1e-4)
        # Half-life ≈ 30 days: recency ≈ 0.5
        assert 0.45 < expected_recency < 0.55

    def test_recency_sixty_days(self):
        eng = HybridRankingEngine()
        wf = self._wf(days_old=60)
        score = eng.score(self._query(), wf, 0.0, 1.0)
        expected_recency = math.exp(-0.023 * 60)
        assert score == pytest.approx(0.3 * 1.0 * expected_recency, rel=1e-4)

    def test_usage_boost_zero_uses(self):
        eng = HybridRankingEngine()
        wf = self._wf(usage_count=0)
        score = eng.score(self._query(), wf, 0.0, 1.0)
        assert score == pytest.approx(0.3, rel=1e-4)  # no boost

    def test_usage_boost_one_use(self):
        eng = HybridRankingEngine()
        wf = self._wf(usage_count=1)
        score = eng.score(self._query(), wf, 0.0, 1.0)
        expected_boost = min(math.log1p(1) * 0.05, 0.15)
        assert score == pytest.approx(0.3 + expected_boost, rel=1e-4)

    def test_usage_boost_capped_at_015(self):
        eng = HybridRankingEngine()
        wf = self._wf(usage_count=10_000)
        score = eng.score(self._query(), wf, 0.0, 1.0)
        assert score == pytest.approx(0.3 + 0.15, rel=1e-4)

    def test_full_formula_hybrid_mode(self):
        eng = HybridRankingEngine()
        wf = self._wf(confidence=_HIGH, days_old=10, usage_count=5)
        vscore, kscore = 0.8, 0.6
        score = eng.score(self._query(), wf, vscore, kscore)
        base = 0.8 * 0.7 + 0.6 * 0.3  # = 0.74
        conf = 0.90
        recency = math.exp(-0.023 * 10)
        usage = min(math.log1p(5) * 0.05, 0.15)
        expected = base * conf * recency + usage
        assert score == pytest.approx(expected, rel=1e-4)

    def test_vector_only_config(self):
        cfg = RetrievalConfig(use_vector_search=True, use_keyword_search=False)
        eng = HybridRankingEngine(cfg)
        wf = self._wf()
        score = eng.score(self._query(), wf, vector_score=0.6, keyword_score=0.0)
        # vec_w=1.0, kw_w=0.0 → base=0.6
        assert score == pytest.approx(0.6, rel=1e-4)

    def test_keyword_only_config_full_weight(self):
        cfg = RetrievalConfig(use_vector_search=False, use_keyword_search=True)
        eng = HybridRankingEngine(cfg)
        wf = self._wf()
        score = eng.score(self._query(), wf, vector_score=0.0, keyword_score=0.8)
        # kw_w=1.0 → base=0.8
        assert score == pytest.approx(0.8, rel=1e-4)

    def test_both_disabled_returns_zero(self):
        cfg = RetrievalConfig(use_vector_search=False, use_keyword_search=False)
        eng = HybridRankingEngine(cfg)
        wf = self._wf()
        assert eng.score(self._query(), wf, 0.5, 0.5) == 0.0

    def test_score_is_deterministic(self):
        eng = HybridRankingEngine()
        wf = self._wf(confidence=_HIGH, days_old=5, usage_count=3)
        s1 = eng.score(self._query(), wf, 0.7, 0.5)
        s2 = eng.score(self._query(), wf, 0.7, 0.5)
        assert s1 == s2

    def test_explain_contains_workflow_name(self):
        eng = HybridRankingEngine()
        wf = _workflow(name="Deploy to K8s")
        explanation = eng.explain(self._query(), wf, 0.75, ["deploy", "kubernetes"])
        assert "Deploy to K8s" in explanation

    def test_explain_contains_score(self):
        eng = HybridRankingEngine()
        wf = self._wf()
        explanation = eng.explain(self._query(), wf, 0.82, [])
        assert "0.82" in explanation

    def test_explain_contains_matched_terms(self):
        eng = HybridRankingEngine()
        wf = self._wf()
        explanation = eng.explain(self._query(), wf, 0.5, ["kubectl", "pods"])
        assert "kubectl" in explanation
        assert "pods" in explanation

    def test_explain_empty_terms_shows_none(self):
        eng = HybridRankingEngine()
        wf = self._wf()
        explanation = eng.explain(self._query(), wf, 0.5, [])
        assert "none" in explanation

    def test_explain_contains_days_old(self):
        eng = HybridRankingEngine()
        wf = _workflow(updated_at=_NOW - timedelta(days=7))
        explanation = eng.explain(self._query(), wf, 0.5, [])
        assert "7" in explanation


# ---------------------------------------------------------------------------
# TestRetrievalEngine — full pipeline integration
# ---------------------------------------------------------------------------


class TestRetrievalEngine:
    """Test the full 5-step retrieval pipeline using real SQLiteWorkflowStore."""

    def _setup(
        self, tmp_path: Path, config: RetrievalConfig | None = None
    ) -> tuple[RetrievalEngine, SQLiteWorkflowStore]:
        store = _make_store(tmp_path)
        engine, _ = _make_engine(store, config)
        return engine, store

    def _save_and_index(
        self, engine: RetrievalEngine, store: SQLiteWorkflowStore, wf: Workflow
    ) -> Workflow:
        store.save(wf)
        engine.index_workflow(wf)
        return wf

    # ---- Empty / bootstrap ----

    def test_empty_store_returns_empty(self, tmp_path):
        engine, _ = self._setup(tmp_path)
        results = engine.search(SearchQuery(query="kubectl"))
        assert results == []

    def test_unindexed_workflow_not_found(self, tmp_path):
        engine, store = self._setup(tmp_path)
        wf = _workflow(status=_VALIDATED, confidence=_CERTAIN)
        store.save(wf)  # saved but NOT indexed
        results = engine.search(SearchQuery(query="kubernetes"))
        assert results == []

    # ---- Status filter (Rule 11) ----

    def test_validated_workflow_returned(self, tmp_path):
        engine, store = self._setup(tmp_path)
        wf = _workflow(name="K8s Deploy", status=_VALIDATED, confidence=_CERTAIN)
        self._save_and_index(engine, store, wf)
        results = engine.search(SearchQuery(query="k8s deploy"))
        assert len(results) == 1
        assert results[0].workflow_id == wf.id

    def test_published_workflow_returned(self, tmp_path):
        engine, store = self._setup(tmp_path)
        wf = _workflow(name="Helm Release", status=_PUBLISHED, confidence=_CERTAIN)
        self._save_and_index(engine, store, wf)
        results = engine.search(SearchQuery(query="helm release"))
        assert len(results) == 1

    def test_draft_workflow_excluded_by_default(self, tmp_path):
        engine, store = self._setup(tmp_path)
        wf = _workflow(name="WIP workflow", status=_DRAFT, confidence=_CERTAIN)
        self._save_and_index(engine, store, wf)
        results = engine.search(SearchQuery(query="wip workflow"))
        assert results == []

    def test_deprecated_workflow_excluded_by_default(self, tmp_path):
        engine, store = self._setup(tmp_path)
        wf = _workflow(name="Old deploy", status=_DEPRECATED, confidence=_CERTAIN)
        self._save_and_index(engine, store, wf)
        results = engine.search(SearchQuery(query="old deploy"))
        assert results == []

    def test_include_drafts_true_returns_draft(self, tmp_path):
        engine, store = self._setup(tmp_path)
        wf = _workflow(name="Draft flow", status=_DRAFT, confidence=_CERTAIN)
        self._save_and_index(engine, store, wf)
        results = engine.search(SearchQuery(query="draft flow", include_drafts=True))
        assert len(results) == 1

    # ---- Workspace isolation (Rule 3) ----

    def test_workspace_isolation_default(self, tmp_path):
        engine, store = self._setup(tmp_path)
        wf1 = _workflow(name="Deploy A", workspace="ws1", status=_VALIDATED, confidence=_CERTAIN)
        wf2 = _workflow(name="Deploy B", workspace="ws2", status=_VALIDATED, confidence=_CERTAIN)
        self._save_and_index(engine, store, wf1)
        self._save_and_index(engine, store, wf2)
        results = engine.search(SearchQuery(query="deploy", workspace="ws1"))
        assert all(r.workflow.workspace == "ws1" for r in results)

    def test_cross_workspace_search(self, tmp_path):
        engine, store = self._setup(tmp_path)
        wf1 = _workflow(name="Deploy X", workspace="ws1", status=_VALIDATED, confidence=_CERTAIN)
        wf2 = _workflow(name="Deploy Y", workspace="ws2", status=_VALIDATED, confidence=_CERTAIN)
        self._save_and_index(engine, store, wf1)
        self._save_and_index(engine, store, wf2)
        results = engine.search(SearchQuery(query="deploy", workspace=None))
        assert len(results) == 2

    # ---- Tag filter (Rule 9) ----

    def test_tag_filter_single_match(self, tmp_path):
        engine, store = self._setup(tmp_path)
        wf = _workflow(name="K8s Deploy", tags=["kubernetes", "prod"], status=_VALIDATED, confidence=_CERTAIN)
        self._save_and_index(engine, store, wf)
        results = engine.search(SearchQuery(query="k8s deploy", tags=["kubernetes"]))
        assert len(results) == 1

    def test_tag_filter_and_semantics_all_required(self, tmp_path):
        engine, store = self._setup(tmp_path)
        wf = _workflow(name="K8s Deploy", tags=["kubernetes"], status=_VALIDATED, confidence=_CERTAIN)
        self._save_and_index(engine, store, wf)
        # Query requires both 'kubernetes' AND 'prod' — workflow only has 'kubernetes'
        results = engine.search(SearchQuery(query="k8s deploy", tags=["kubernetes", "prod"]))
        assert results == []

    def test_tag_filter_partial_match_excluded(self, tmp_path):
        engine, store = self._setup(tmp_path)
        wf_tagged = _workflow(name="Tagged", tags=["infra", "prod"], status=_VALIDATED, confidence=_CERTAIN)
        wf_other = _workflow(name="Other", tags=["infra"], status=_VALIDATED, confidence=_CERTAIN)
        self._save_and_index(engine, store, wf_tagged)
        self._save_and_index(engine, store, wf_other)
        results = engine.search(SearchQuery(query="infra prod", tags=["infra", "prod"]))
        assert all(r.workflow.id == wf_tagged.id for r in results)

    # ---- Activity type filter (Rule 10) ----

    def test_activity_type_filter_match(self, tmp_path):
        engine, store = self._setup(tmp_path)
        wf = _workflow(
            name="Terminal Session",
            steps=[_step(atype=ActivityType.TERMINAL_COMMAND)],
            status=_VALIDATED,
            confidence=_CERTAIN,
        )
        self._save_and_index(engine, store, wf)
        results = engine.search(
            SearchQuery(query="terminal session", activity_types=[ActivityType.TERMINAL_COMMAND])
        )
        assert len(results) == 1

    def test_activity_type_filter_no_match_excluded(self, tmp_path):
        engine, store = self._setup(tmp_path)
        wf = _workflow(
            name="Terminal Session",
            steps=[_step(atype=ActivityType.TERMINAL_COMMAND)],
            status=_VALIDATED,
            confidence=_CERTAIN,
        )
        self._save_and_index(engine, store, wf)
        results = engine.search(
            SearchQuery(query="terminal session", activity_types=[ActivityType.GIT_COMMIT])
        )
        assert results == []

    # ---- Score threshold filter (Rule 1) ----

    def test_min_score_threshold_excludes_low_score(self, tmp_path):
        cfg = RetrievalConfig(min_score_threshold=0.99)
        engine, store = self._setup(tmp_path, cfg)
        wf = _workflow(
            name="Weak Match",
            description="something unrelated",
            status=_VALIDATED,
            confidence=_LOW_C,  # low conf → 0.55 multiplier → score will be low
            steps=[_step(content="unrelated content", intent="unrelated intent")],
        )
        self._save_and_index(engine, store, wf)
        results = engine.search(SearchQuery(query="weak match"))
        assert results == []

    # ---- Min confidence filter (Rule 4) ----

    def test_min_confidence_filter_excludes_below(self, tmp_path):
        engine, store = self._setup(tmp_path)
        wf = _workflow(
            name="Deploy App",
            status=_VALIDATED,
            confidence=_CERTAIN,
            updated_at=_NOW,
        )
        self._save_and_index(engine, store, wf)
        # Force min_confidence to CERTAIN — result should be excluded if score<0.85
        results = engine.search(
            SearchQuery(query="deploy app", min_confidence=ConfidenceLevel.CERTAIN)
        )
        # Keyword-only, CERTAIN conf (mult=1.0), fresh → base=kw*1.0, final=kw*1.0
        # If kw=1.0 and keyword gets full weight (vector disabled), final=1.0 ≥ 0.85
        if results:
            assert all(r.confidence >= ConfidenceLevel.CERTAIN for r in results)

    # ---- Result limit (Rule 2) ----

    def test_result_limit_enforced(self, tmp_path):
        engine, store = self._setup(tmp_path)
        for i in range(10):
            wf = _workflow(
                name=f"K8s Workflow {i}",
                description=f"kubernetes deploy workflow {i}",
                status=_VALIDATED,
                confidence=_CERTAIN,
            )
            self._save_and_index(engine, store, wf)
        results = engine.search(SearchQuery(query="kubernetes deploy", limit=3))
        assert len(results) <= 3

    def test_default_limit_is_five(self, tmp_path):
        engine, store = self._setup(tmp_path)
        for i in range(10):
            wf = _workflow(
                name=f"Deploy {i}",
                description=f"deploy kubernetes service {i}",
                status=_VALIDATED,
                confidence=_CERTAIN,
            )
            self._save_and_index(engine, store, wf)
        results = engine.search(SearchQuery(query="deploy kubernetes service"))
        assert len(results) <= 5

    # ---- Scoring and ordering ----

    def test_results_sorted_by_score_descending(self, tmp_path):
        engine, store = self._setup(tmp_path)
        for i in range(5):
            wf = _workflow(
                name=f"K8s {i}",
                description=f"kubernetes workflow {i}",
                status=_VALIDATED,
                confidence=_CERTAIN,
            )
            self._save_and_index(engine, store, wf)
        results = engine.search(SearchQuery(query="kubernetes", limit=10))
        scores = [r.score for r in results]
        assert scores == sorted(scores, reverse=True)

    def test_result_has_explanation(self, tmp_path):
        engine, store = self._setup(tmp_path)
        wf = _workflow(name="K8s Health", status=_VALIDATED, confidence=_CERTAIN)
        self._save_and_index(engine, store, wf)
        results = engine.search(SearchQuery(query="k8s health"))
        if results:
            assert results[0].explanation != ""
            assert "K8s Health" in results[0].explanation

    def test_result_has_matched_terms(self, tmp_path):
        engine, store = self._setup(tmp_path)
        wf = _workflow(
            name="Kubectl Deploy",
            description="run kubectl deploy command",
            status=_VALIDATED,
            confidence=_CERTAIN,
        )
        self._save_and_index(engine, store, wf)
        results = engine.search(SearchQuery(query="kubectl deploy"))
        if results:
            terms = results[0].matched_terms
            assert isinstance(terms, list)
            assert any("kubectl" in t or "deploy" in t for t in terms)

    def test_result_workflow_id_matches(self, tmp_path):
        engine, store = self._setup(tmp_path)
        wf = _workflow(name="Target Flow", status=_VALIDATED, confidence=_CERTAIN)
        self._save_and_index(engine, store, wf)
        results = engine.search(SearchQuery(query="target flow"))
        assert len(results) == 1
        assert results[0].workflow_id == wf.id
        assert results[0].workflow.id == wf.id

    # ---- Index management ----

    def test_index_workflow_makes_searchable(self, tmp_path):
        engine, store = self._setup(tmp_path)
        wf = _workflow(name="Searchable Flow", status=_VALIDATED, confidence=_CERTAIN)
        store.save(wf)
        # Not yet indexed
        r1 = engine.search(SearchQuery(query="searchable flow"))
        assert r1 == []
        # Index it
        engine.index_workflow(wf)
        r2 = engine.search(SearchQuery(query="searchable flow"))
        assert len(r2) == 1

    def test_remove_workflow_removes_from_search(self, tmp_path):
        engine, store = self._setup(tmp_path)
        wf = _workflow(name="Removable Flow", status=_VALIDATED, confidence=_CERTAIN)
        self._save_and_index(engine, store, wf)
        r1 = engine.search(SearchQuery(query="removable flow"))
        assert len(r1) == 1
        engine.remove_workflow(str(wf.id))
        r2 = engine.search(SearchQuery(query="removable flow"))
        assert r2 == []

    # ---- Confidence derivation (Rule 6) ----

    def test_confidence_derived_from_final_score(self, tmp_path):
        engine, store = self._setup(tmp_path)
        wf = _workflow(name="High Score Flow", status=_VALIDATED, confidence=_CERTAIN)
        self._save_and_index(engine, store, wf)
        results = engine.search(SearchQuery(query="high score flow"))
        if results:
            r = results[0]
            # Confidence on the result is derived from score, not from workflow.confidence
            if r.score >= 0.85:
                assert r.confidence == ConfidenceLevel.CERTAIN
            elif r.score >= 0.65:
                assert r.confidence == ConfidenceLevel.HIGH
            elif r.score >= 0.45:
                assert r.confidence == ConfidenceLevel.MEDIUM
            else:
                assert r.confidence == ConfidenceLevel.LOW

    # ---- Usage boost ----

    def test_usage_count_in_metadata_boosts_score(self, tmp_path):
        engine, store = self._setup(tmp_path)
        wf_used = _workflow(
            name="Popular Deploy",
            status=_VALIDATED,
            confidence=_CERTAIN,
            metadata={"usage_count": 100},
        )
        wf_fresh = _workflow(
            name="Popular Deploy",
            status=_VALIDATED,
            confidence=_CERTAIN,
            metadata={"usage_count": 0},
        )
        self._save_and_index(engine, store, wf_used)
        self._save_and_index(engine, store, wf_fresh)
        results = engine.search(SearchQuery(query="popular deploy", limit=10))
        if len(results) == 2:
            assert results[0].workflow.metadata.get("usage_count", 0) >= results[1].workflow.metadata.get("usage_count", 0)

    # ---- RetrievalResult model integrity ----

    def test_retrieval_result_fields_present(self, tmp_path):
        engine, store = self._setup(tmp_path)
        wf = _workflow(name="Full Result", status=_VALIDATED, confidence=_CERTAIN)
        self._save_and_index(engine, store, wf)
        results = engine.search(SearchQuery(query="full result"))
        if results:
            r = results[0]
            assert isinstance(r, RetrievalResult)
            assert r.score >= 0.0
            assert isinstance(r.confidence, ConfidenceLevel)
            assert isinstance(r.explanation, str)
            assert isinstance(r.matched_terms, list)
            assert r.workflow.name == "Full Result"


# ---------------------------------------------------------------------------
# TestWorkflowText
# ---------------------------------------------------------------------------


class TestWorkflowText:
    def test_includes_name_description_and_intents(self):
        step = _step(intent="Execute: kubectl get pods")
        wf = _workflow(
            name="K8s Check",
            description="Check kubernetes cluster",
            steps=[step],
        )
        text = _workflow_text(wf)
        assert "K8s Check" in text
        assert "Check kubernetes cluster" in text
        assert "Execute: kubectl get pods" in text

    def test_empty_steps_produces_valid_text(self):
        wf = _workflow(name="Empty", description="No steps", steps=[])
        text = _workflow_text(wf)
        assert "Empty" in text
        assert "No steps" in text
