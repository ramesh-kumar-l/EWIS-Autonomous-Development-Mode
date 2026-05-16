# Retrieval Rules

These rules govern all retrieval operations in EWIS. They must be followed by every implementation of `IVectorIndex`, `IWorkflowStore`, and the retrieval pipeline.

---

## Rule 1: Never Return Below Threshold

Results with a final composite score below `RetrievalConfig.min_score_threshold` (default: 0.3) MUST be excluded.

Zero results is better than a bad result. The system must never pad result sets with low-confidence workflows to meet a count target.

---

## Rule 2: Hard Result Cap

Results are always capped at `SearchQuery.limit` (default: 5, max: 50). This cap is enforced AFTER scoring and sorting.

The system should aim for 3–5 excellent results, not 50 mediocre ones.

---

## Rule 3: Workspace Isolation is Default

Every retrieval query is scoped to `SearchQuery.workspace` by default. If `workspace` is set, only workflows from that workspace are returned.

Cross-workspace search requires `workspace=None` explicitly in the query. This must be documented in API responses.

---

## Rule 4: Confidence Minimum Filter

If `SearchQuery.min_confidence` is set, discard any result whose `ConfidenceLevel` is below the threshold before returning.

Ordering: `low < medium < high < certain`

---

## Rule 5: Hybrid Score Composition

The final retrieval score is computed as:

```
base_score = (vector_score * vector_weight) + (keyword_score * keyword_weight)
```

Default weights from `RetrievalConfig`:
- `vector_weight = 0.7`
- `keyword_weight = 0.3`

If vector search is disabled (`use_vector_search=False`), use keyword_score with full weight.
If keyword search is disabled (`use_keyword_search=False`), use vector_score with full weight.

---

## Rule 6: Confidence Level Derivation

Confidence levels are derived from the final composite score:

| Score Range | Confidence Level |
|---|---|
| ≥ 0.85 | `certain` |
| ≥ 0.65 | `high` |
| ≥ 0.45 | `medium` |
| ≥ 0.30 | `low` |
| < 0.30 | excluded |

---

## Rule 7: Explainability Required

Every `RetrievalResult` MUST include:
- `explanation`: a human-readable sentence describing why this workflow was returned
- `matched_terms`: the list of query terms that contributed to keyword score
- `score`: the final composite score (not hidden)

Engineers must be able to understand why a result was returned. Black-box retrieval destroys trust.

---

## Rule 8: Retrieval is Read-Only

The retrieval pipeline MUST NOT modify any stored workflows. Retrieval only reads. Any ranking signals (e.g., usage_count) are updated asynchronously, not during retrieval.

---

## Rule 9: Tag Filters Are Intersective

If `SearchQuery.tags` is non-empty, results MUST match ALL specified tags (AND semantics, not OR).

Tag filtering happens BEFORE scoring to reduce the candidate set.

---

## Rule 10: Activity Type Filter

If `SearchQuery.activity_types` is non-empty, only workflows that contain at least one step of a matching `ActivityType` are included in the candidate set.

---

## Rule 11: Workflow Status Filter

Only workflows with `status` in `["validated", "published"]` are returned by default retrieval.

Draft and deprecated workflows are excluded from user-facing search results unless explicitly requested via the `include_drafts=True` parameter.

---

## Retrieval Pipeline Order

```
1. Candidate Selection
   - Filter by workspace
   - Filter by status (validated, published)
   - Filter by tags (if specified)
   - Filter by activity_types (if specified)

2. Scoring
   - Compute vector similarity scores (if enabled)
   - Compute keyword match scores (if enabled)
   - Compute composite base_score

3. Ranking Adjustments
   - Apply confidence multiplier
   - Apply recency factor
   - Apply usage boost

4. Filtering
   - Discard results below min_score_threshold
   - Derive ConfidenceLevel from final score
   - Discard results below min_confidence

5. Output
   - Sort by final score descending
   - Apply limit cap
   - Construct RetrievalResult objects with explanations
```
