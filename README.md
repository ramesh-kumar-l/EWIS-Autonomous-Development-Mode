# EWIS — Engineering Workflow Intelligence SDK

**Local-first. Zero telemetry. Deterministic.**

EWIS ingests engineering activity (terminal sessions, logs, scripts, AI chats, git history), extracts reusable workflows, and retrieves them semantically — all locally, with no network calls and no data leaving your machine.

## Why EWIS

- **Preserve context** — capture what you did, not just what you built
- **Reuse intelligence** — find the exact kubectl sequence that fixed a production incident six months ago
- **Air-gap friendly** — SQLite storage, optional FAISS search, zero cloud dependency
- **Secret-safe** — 13 built-in regex redaction patterns applied before any content is stored

---

## Installation

```bash
pip install ewis
```

### With ML-powered semantic search (optional)

```bash
pip install ewis[ml]
```

Adds `sentence-transformers` and `faiss-cpu` for vector similarity search alongside the default BM25 keyword search.

### Development

```bash
git clone <repo>
cd ewis
pip install -e ".[dev]"
pytest
```

---

## Quickstart — Python SDK

```python
from pathlib import Path
from ewis.config.settings import EWISConfig, StorageConfig, IngestionConfig
from ewis.storage.sqlite import SQLiteActivityStore, SQLiteWorkflowStore
from ewis.ingestion import TerminalIngester, RegexSecretRedactor
from ewis.intelligence import ActivityWorkflowExtractor, WorkflowDeduplicator
from ewis.retrieval import KeywordIndex, RetrievalConfig, RetrievalEngine
from ewis.core.types import ActivityType, SearchQuery, WorkflowStatus

# 1. Configure
config = EWISConfig(
    workspace="payments",
    storage=StorageConfig(db_path=Path("~/.ewis/ewis.db").expanduser()),
    ingestion=IngestionConfig(redact_secrets=True),
)

# 2. Set up stores
activity_store = SQLiteActivityStore(config.storage.db_path)
workflow_store = SQLiteWorkflowStore(config.storage.db_path)

# 3. Ingest terminal commands (secrets auto-redacted)
ingester = TerminalIngester(
    activity_store, RegexSecretRedactor(), config.ingestion, workspace="payments"
)
ingester.ingest("terminal", "kubectl get pods -n payments", session_id="incident-42")
ingester.ingest("terminal", "kubectl describe pod payments-api-7f4b9", session_id="incident-42")
ingester.ingest("terminal", "kubectl rollout restart deploy/payments-api", session_id="incident-42")

# 4. Extract and store workflows
activities = activity_store.list_by_type(ActivityType.TERMINAL_COMMAND, workspace="payments")
workflows = WorkflowDeduplicator().deduplicate(ActivityWorkflowExtractor().extract(activities))

for wf in workflows:
    validated = wf.model_copy(update={"status": WorkflowStatus.VALIDATED})
    workflow_store.save(validated)

# 5. Search
keyword_index = KeywordIndex()
for wf in workflow_store.list(workspace="payments"):
    keyword_index.index(str(wf.id), f"{wf.name} {wf.description}")

engine = RetrievalEngine(
    workflow_store, keyword_index,
    config=RetrievalConfig(use_vector_search=False),
)
results = engine.search(SearchQuery(query="kubectl rollout restart", workspace="payments"))

for r in results:
    print(f"{r.score:.3f}  {r.workflow.name}")
    for step in r.workflow.steps:
        print(f"  {step.sequence}. {step.content}")
```

### Optional: FAISS semantic search

```python
from ewis.retrieval import FaissVectorIndex  # requires ewis[ml]

vector_index = FaissVectorIndex(model_name="all-MiniLM-L6-v2")
engine = RetrievalEngine(workflow_store, keyword_index, vector_index=vector_index)
# Hybrid search: 70% vector + 30% BM25 (weights configurable)
```

### Export as playbook

```python
from ewis.playbooks import MarkdownPlaybookGenerator, YAMLPlaybookGenerator, JSONPlaybookGenerator

workflow = workflow_store.get(str(results[0].workflow_id))

print(MarkdownPlaybookGenerator().generate(workflow))   # GitHub-flavoured Markdown
print(YAMLPlaybookGenerator().generate(workflow))       # YAML
print(JSONPlaybookGenerator().generate(workflow))        # JSON
```

---

## Quickstart — CLI

Installation creates the `ewis` command:

```bash
# Ingest activity from multiple sources
ewis ingest terminal "kubectl apply -f deployment.yaml" --session incident-42
ewis ingest terminal "kubectl rollout status deployment/api" --session incident-42
ewis ingest git-commit "fix: resolve race condition in payment processor" --author alice
ewis ingest log "ERROR: connection pool exhausted" --level ERROR
ewis ingest script ./scripts/deploy.sh
ewis ingest ai-chat "User: how do I debug OOM?\nAssistant: ..." --model claude-3

# Search (validated/published workflows only by default)
ewis search "kubectl rollout"
ewis search "deploy production" --format json --limit 10

# Include draft workflows (not-yet-validated extractions)
ewis search "kubectl" --include-drafts

# Browse stored workflows
ewis workflows list
ewis workflows list --all-workspaces
ewis workflows show <workflow-id>       # full UUID or first 8 chars

# Export a workflow as a playbook
ewis export <workflow-id>                            # markdown to stdout
ewis export <workflow-id> --format yaml              # yaml to stdout
ewis export <workflow-id> --format json --output out.json

# Use a named workspace
ewis --workspace payments ingest terminal "stripe logs tail"
ewis --workspace payments search "stripe"
```

---

## Configuration

Configuration is layered: defaults → `.env` file → environment variables.

| Environment variable | Default | Description |
|---|---|---|
| `EWIS_WORKSPACE` | `default` | Active workspace |
| `EWIS_STORAGE_DB_PATH` | `~/.ewis/ewis.db` | SQLite database path |
| `EWIS_STORAGE_PLAYBOOK_DIR` | `~/.ewis/playbooks` | Playbook output directory |
| `EWIS_STORAGE_INDEX_DIR` | `~/.ewis/index` | Keyword index directory |
| `EWIS_INGESTION_REDACT_SECRETS` | `true` | Strip secrets before storage |
| `EWIS_RETRIEVAL_DEFAULT_LIMIT` | `5` | Max results per search |
| `EWIS_RETRIEVAL_MIN_SCORE_THRESHOLD` | `0.3` | Minimum relevance score |
| `EWIS_RETRIEVAL_USE_VECTOR_SEARCH` | `true` | Enable FAISS vector search |
| `EWIS_RETRIEVAL_USE_KEYWORD_SEARCH` | `true` | Enable BM25 keyword search |

---

## Architecture

```
Activity Sources          Intelligence              Retrieval
────────────────          ────────────              ─────────
TerminalIngester ─┐       ActivityWorkflow   ──────▶ KeywordIndex (BM25)
LogIngester      ─┤       Extractor                  FaissVectorIndex (optional)
ScriptIngester   ─┼──────▶WorkflowDedup     ──────▶ HybridRankingEngine
GitCommitIngester─┤       ExtractionScorer           RetrievalEngine
AIChatIngester   ─┘
                                                     ▼
Storage                   Playbooks          SearchQuery → RetrievalResult[]
────────────────          ─────────
SQLiteActivityStore       MarkdownGenerator
SQLiteWorkflowStore       YAMLGenerator
FileSystemStore           JSONGenerator
```

### Workflow lifecycle

```
DRAFT → VALIDATED → PUBLISHED → DEPRECATED
```

The extractor produces `DRAFT` workflows. Only `VALIDATED` and `PUBLISHED` workflows appear in default search. Use `--include-drafts` (CLI) or `include_drafts=True` (SDK) to include drafts.

---

## Secret Redaction

`RegexSecretRedactor` detects and redacts 13 built-in patterns before any content is stored:

- AWS access keys and secret access keys
- GitHub personal access tokens (classic and fine-grained)
- Generic API keys and bearer tokens
- PEM private key headers
- Connection strings with embedded credentials
- Basic-auth URLs (`user:pass@host`)
- JWT tokens
- SSH private key headers

```python
from ewis.ingestion import RegexSecretRedactor

redactor = RegexSecretRedactor()
clean, was_redacted = redactor.redact("API_KEY=sk-abc123secret")
detected = redactor.detect("Bearer eyJhbGciOiJIUzI1NiJ9...")
```

---

## Design Principles

| Principle | Meaning |
|---|---|
| Local-first | All data stays on your machine. No cloud upload. |
| Zero telemetry | No usage tracking, no analytics, no phoning home. |
| Deterministic | Same input always produces the same output. |
| Composable | Every component has an explicit ABC interface. |
| Trustworthy | Retrieval precision over recall — 3 great results beat 50 mediocre ones. |

---

## Running Tests

```bash
pytest                        # all tests (~530+)
pytest tests/unit/            # unit tests only
pytest tests/integration/     # integration tests (real SQLite, no mocks)
pytest --cov=ewis             # with coverage
```

**Test counts by phase:**

| Phase | Module | Tests |
|---|---|---|
| 1 | core types, storage, config | 63 |
| 2 | ingestion (all source types) | 95 |
| 3 | intelligence (extraction, scoring, dedup) | 54 |
| 4 | retrieval (BM25, ranking, engine) | 65 |
| 5 | playbooks (markdown, yaml, json) | 101 |
| 6 | observability (metrics, tracing) | 76 |
| 7 | CLI (all commands) | 57 |
| 8 | integration (end-to-end pipeline) | 20+ |
| **Total** | | **531+** |

---

## Project Status

| Phase | Status |
|---|---|
| Phase 1: Core types, interfaces, storage | Complete |
| Phase 2: Ingestion layer | Complete |
| Phase 3: Intelligence layer | Complete |
| Phase 4: Retrieval layer | Complete |
| Phase 5: Playbook generators | Complete |
| Phase 6: Observability | Complete |
| Phase 7: CLI | Complete |
| Phase 8: Integration + Packaging | Complete |

---

## License

MIT
