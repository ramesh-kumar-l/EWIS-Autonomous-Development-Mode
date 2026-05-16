# EWIS System Architecture

## Overview

EWIS is a local-first Engineering Workflow Intelligence SDK. It ingests engineering activity from multiple sources, extracts reusable workflows, indexes them semantically, and retrieves relevant playbooks on demand.

**Core invariant:** All processing is local. No data leaves the machine.

---

## Component Map

```
┌─────────────────────────────────────────────────────────────────┐
│                        EWIS SDK                                 │
│                                                                 │
│  ┌──────────────┐    ┌──────────────┐    ┌──────────────────┐  │
│  │  Ingestion   │───▶│ Intelligence │───▶│    Retrieval     │  │
│  │              │    │              │    │                  │  │
│  │ - Terminal   │    │ - Workflow   │    │ - Vector Index   │  │
│  │ - Logs       │    │   Detection  │    │ - Semantic Search│  │
│  │ - Scripts    │    │ - Grouping   │    │ - Keyword Search │  │
│  │ - AI Chat    │    │ - Dedup      │    │ - Scoring        │  │
│  │ - Git        │    │ - Ranking    │    │ - Recall         │  │
│  └──────┬───────┘    └──────┬───────┘    └────────┬─────────┘  │
│         │                  │                      │             │
│         ▼                  ▼                      ▼             │
│  ┌─────────────────────────────────────────────────────────┐   │
│  │                    Storage Layer                        │   │
│  │   SQLite (activities, workflows)  +  Filesystem (files) │   │
│  └─────────────────────────────────────────────────────────┘   │
│                                                                 │
│  ┌──────────────┐    ┌──────────────┐    ┌──────────────────┐  │
│  │  Playbooks   │    │Observability │    │   CLI / SDK API  │  │
│  │              │    │              │    │                  │  │
│  │ - Markdown   │    │ - Metrics    │    │ - Click CLI      │  │
│  │ - YAML       │    │ - Tracing    │    │ - Python API     │  │
│  │ - JSON       │    │ - Analytics  │    │ - Plugin Hooks   │  │
│  └──────────────┘    └──────────────┘    └──────────────────┘  │
└─────────────────────────────────────────────────────────────────┘
```

---

## Data Flow

```
Raw Activity (terminal cmd, log line, git commit, ...)
    │
    ▼ [Ingestion Layer]
RawActivity (typed, timestamped, redacted, workspace-scoped)
    │
    ▼ [Storage: SQLite activities table]
    │
    ▼ [Intelligence Layer]
WorkflowStep[] → Workflow (named, described, confidence-scored)
    │
    ▼ [Storage: SQLite workflows table]
    │
    ├──▶ [Vector Index: FAISS/keyword index]
    │
    ▼ [Retrieval Layer]
RetrievalResult[] (scored, ranked, explained)
    │
    ▼ [Playbook Layer]
Markdown / YAML / JSON playbook (filesystem)
```

---

## Module Responsibilities

| Module | Owns | Does NOT own |
|---|---|---|
| `core` | Types, interfaces, errors, logging | Business logic |
| `config` | Configuration loading and validation | Defaults policy |
| `storage` | SQLite + filesystem persistence | Query intelligence |
| `ingestion` | Parsing raw sources into RawActivity | Workflow logic |
| `intelligence` | Workflow extraction, dedup, ranking | Storage, retrieval |
| `retrieval` | Vector index, search, scoring | Workflow generation |
| `playbooks` | Output formatting | Retrieval logic |
| `observability` | Metrics, tracing | Business logic |
| `cli` | User interface | SDK internals |

---

## Storage Architecture

**Primary store:** SQLite via SQLAlchemy 2.0 (ORM mapped columns)
- Location: `~/.ewis/ewis.db` (configurable)
- Tables: `activities`, `workflows`, `workflow_templates`
- Indexed: `activity_type`, `timestamp`, `workspace`, `status`

**Vector index:** FAISS (flat L2, optional ML extras)
- Location: `~/.ewis/index/` (configurable)
- Embedding model: `all-MiniLM-L6-v2` (sentence-transformers)
- Falls back to keyword-only search if ML not installed

**Playbook store:** Filesystem
- Location: `~/.ewis/playbooks/` (configurable)
- Format: `.md` (markdown), `.yaml`, `.json`
- Name sanitization enforced (path traversal prevented)

---

## Security Architecture

- Secret redaction runs on ALL content before storage (configurable)
- Workspace isolation: queries always scoped to workspace unless overridden
- No network I/O in hot path (embeddings are local)
- Path traversal prevention in FileSystemStore
- Content size limits enforced at ingestion boundary

---

## Extensibility Points

- `IActivityIngester`: Add new ingestion sources via plugin
- `IWorkflowExtractor`: Add custom extraction strategies
- `IVectorIndex`: Swap vector backend (FAISS → Chroma → custom)
- `IPlaybookGenerator`: Add new output formats
- `IMetricsCollector`: Plug in observability backends

---

## Technology Choices

| Technology | Choice | Reason |
|---|---|---|
| Language | Python 3.11+ | Typing, ecosystem, AI/ML tooling |
| Data validation | Pydantic v2 | Performance, type safety, settings |
| Logging | structlog | Structured, composable, testable |
| Database | SQLAlchemy 2.0 + SQLite | Local-first, zero deps |
| Embeddings | sentence-transformers | Local, open-source, quality |
| Vector search | FAISS-CPU | Local, battle-tested, fast |
| CLI | Click | Stable, composable, testable |
| Display | Rich | Professional CLI output |
