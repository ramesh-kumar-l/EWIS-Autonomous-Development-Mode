# Ranking Engine Specification

This document defines the exact scoring model used to rank retrieved workflows.

---

## Score Components

### 1. Vector Similarity Score (`vector_score`)

- Computed via cosine similarity between query embedding and workflow embedding
- Range: 0.0 to 1.0
- Workflow embedding = embedding of `f"{workflow.name}. {workflow.description}. {' '.join(step.intent for step in workflow.steps)}"`
- Model: `all-MiniLM-L6-v2` (sentence-transformers) by default

### 2. Keyword Match Score (`keyword_score`)

- BM25-style term frequency scoring over workflow name, description, and step content
- Range: 0.0 to 1.0 (normalized to top candidate)
- Query is tokenized and matched against workflow text corpus
- Boosts: exact phrase match (+0.2), tag match (+0.1 per tag)

### 3. Base Score

```python
base_score = (vector_score * vector_weight) + (keyword_score * keyword_weight)
# Default: base_score = vector_score * 0.7 + keyword_score * 0.3
```

---

## Adjustment Factors

### Confidence Multiplier

Applied to base_score to reflect how reliable the extracted workflow is.

| ConfidenceLevel | Multiplier |
|---|---|
| `certain` | 1.00 |
| `high` | 0.90 |
| `medium` | 0.75 |
| `low` | 0.55 |

```python
adjusted_score = base_score * confidence_multiplier[workflow.confidence]
```

### Recency Factor

Engineering workflows decay in relevance over time. More recent workflows are preferred.

```python
import math
days_old = (now - workflow.updated_at).days
recency_factor = math.exp(-0.023 * days_old)
# Half-life ≈ 30 days:
# 0 days → 1.00
# 30 days → 0.50
# 60 days → 0.25
# 90 days → 0.125
```

Applied as: `adjusted_score = adjusted_score * recency_factor`

### Usage Boost

Workflows that have been retrieved and used more frequently get a small positive boost.

```python
usage_boost = min(math.log1p(workflow_template.usage_count) * 0.05, 0.15)
# 0 uses → 0.00 boost
# 1 use → 0.035 boost
# 5 uses → 0.089 boost
# 20 uses → 0.15 boost (capped)
```

Applied as: `final_score = adjusted_score + usage_boost`

---

## Final Score Formula

```python
final_score = (
    (vector_score * vector_weight + keyword_score * keyword_weight)  # base
    * confidence_multiplier[workflow.confidence]                      # quality
    * exp(-0.023 * days_old)                                         # recency
    + min(log1p(usage_count) * 0.05, 0.15)                          # usage
)
```

Range: approximately 0.0 to 1.15 (boost can push above 1.0 for heavily used, certain-confidence, brand-new workflows).

---

## Confidence Level Thresholds

After computing `final_score`:

| Final Score | Assigned Confidence |
|---|---|
| ≥ 0.85 | `certain` |
| ≥ 0.65 | `high` |
| ≥ 0.45 | `medium` |
| ≥ 0.30 | `low` |
| < 0.30 | excluded |

---

## Explanation Generation

For each returned result, generate a human-readable explanation:

```python
# Template:
"Matched '{workflow.name}' with {confidence} confidence (score: {score:.2f}). "
"Relevant terms: {matched_terms}. "
"Workflow was last updated {days_old} days ago."
```

---

## Tie Breaking

When two workflows have identical final scores (rare), prefer:
1. Higher `ConfidenceLevel`
2. More recent `updated_at`
3. Alphabetical by `name`

---

## Ranking Engine Invariants

- The ranking engine is **stateless** — given the same inputs, it always produces the same outputs.
- The ranking engine is **read-only** — it never modifies workflows.
- Score components are always logged at DEBUG level for observability.
- The explanation is always deterministic — no random elements.
