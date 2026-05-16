# Architecture Decision Records

## ADR-001: Local-First, Zero Telemetry

**Status:** Accepted  
**Date:** 2026-05-16

**Context:** EWIS will be used by security-sensitive organizations, platform teams, and air-gapped enterprises. Engineering data (commands, logs, AI chats) is sensitive.

**Decision:** All processing runs locally. No network calls during ingestion, extraction, indexing, or retrieval. Telemetry is disabled by default. The `allow_network` config flag (default: False) must be explicitly set to allow any outbound connections.

**Consequences:** Embedding models must be bundled or downloaded once during setup. No cloud-based AI inference. No usage analytics.

---

## ADR-002: SQLite as Primary Store

**Status:** Accepted  
**Date:** 2026-05-16

**Context:** The system needs persistent storage that works locally without a server.

**Decision:** SQLite via SQLAlchemy 2.0 ORM. Tables: `activities`, `workflows`, `workflow_templates`. Indexes on `activity_type`, `timestamp`, `workspace`, `status`.

**Consequences:** No horizontal scaling. Suitable for single-user local deployment. WAL mode enabled for concurrent reads.

**Rejected alternatives:**
- PostgreSQL: requires server, too complex for local-first
- JSON files: poor query performance at scale
- DuckDB: good fit but less mature Python ORM support

---

## ADR-003: Pydantic v2 for All Data Models

**Status:** Accepted  
**Date:** 2026-05-16

**Context:** Need strict typing, validation, and serialization for all data flowing through the system.

**Decision:** All data models use Pydantic v2 BaseModel. Settings use pydantic-settings. Enums use `str, Enum` for JSON serialization compatibility.

**Consequences:** Fast validation. Clear error messages. `model_dump(mode="json")` used for SQLite JSON column storage.

---

## ADR-004: structlog for All Logging

**Status:** Accepted  
**Date:** 2026-05-16

**Context:** Need structured, testable, composable logging throughout the system.

**Decision:** structlog with JSON renderer (production) and ConsoleRenderer (development). All log events carry structured context. `log_context()` context manager for request-scoped context binding.

**Consequences:** All log events are machine-parseable. Log format is consistent across modules. No f-string log messages in production code.

---

## ADR-005: Hybrid Retrieval (Vector + Keyword)

**Status:** Accepted  
**Date:** 2026-05-16

**Context:** Pure vector search can miss exact command names. Pure keyword search misses semantic similarity. Engineers need both.

**Decision:** Hybrid scoring: vector similarity (weight 0.7) + BM25-style keyword matching (weight 0.3). Score = vector_score * 0.7 + keyword_score * 0.3, then adjusted by confidence multiplier and recency factor.

**Consequences:** More complex retrieval pipeline but significantly better results for engineering queries. The `use_vector_search` and `use_keyword_search` flags allow toggling either branch independently.

---

## ADR-006: Confidence Levels over Raw Scores

**Status:** Accepted  
**Date:** 2026-05-16

**Context:** Raw similarity scores (0.0–1.0) are hard for users to interpret and hard to reason about in business logic.

**Decision:** All retrieved workflows carry a `ConfidenceLevel` enum: `low`, `medium`, `high`, `certain`. Computed from score thresholds. Displayed in CLI output. Used as filter in retrieval queries.

**Consequences:** Better UX. Cleaner API. Score thresholds must be documented in retrieval-rules.md.

---

## ADR-007: Secret Redaction Before Storage

**Status:** Accepted  
**Date:** 2026-05-16

**Context:** Terminal sessions and logs contain API keys, passwords, tokens, and other secrets.

**Decision:** All content is redacted by `ISecretRedactor` before being stored. `redaction_status` field tracks state. Ingestion fails safe: if redaction errors, content is rejected, not stored raw.

**Consequences:** Some legitimate content may be redacted (false positives). User can configure custom redaction patterns. `redaction_status = "clean"` marks content as safe.

---

## ADR-008: Optional ML Dependencies

**Status:** Accepted  
**Date:** 2026-05-16

**Context:** `sentence-transformers` and `faiss-cpu` are large dependencies (hundreds of MB). Not all users need vector search.

**Decision:** ML packages are optional: `pip install ewis[ml]`. If not installed, system falls back to keyword-only search. `RetrievalConfig.use_vector_search` is auto-disabled when ML packages are absent.

**Consequences:** Clean install is fast. ML features require explicit opt-in. Graceful degradation at runtime.

---

## ADR-009: Filesystem Store for Playbooks

**Status:** Accepted  
**Date:** 2026-05-16

**Context:** Playbooks are human-readable documents that should be accessible outside EWIS (editors, version control, sharing).

**Decision:** Playbooks stored as files in `~/.ewis/playbooks/`. Format: `.md` (default), `.yaml`, `.json`. FileSystemStore enforces name sanitization and path traversal prevention.

**Consequences:** Easy to browse, version, and share playbooks. No additional database columns needed.

---

## ADR-010: Workspace Isolation by Default

**Status:** Accepted  
**Date:** 2026-05-16

**Context:** Engineers often work across multiple projects. Activities from project A should not appear in searches from project B unless explicitly requested.

**Decision:** Every RawActivity and Workflow carries a `workspace` field. All storage queries are scoped to the current workspace by default. Cross-workspace search requires explicit `workspace=None` in query.

**Consequences:** Better relevance. Prevents cross-project noise. Workspace must be set in config or per-ingestion.
