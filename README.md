# EWIS — Engineering Workflow Intelligence SDK

**Local-first. Zero telemetry. Deterministic.**

EWIS converts your engineering activity into reusable operational intelligence — extracting workflows, building semantic memory, and surfacing relevant playbooks at exactly the moment you need them.

## What it does

- **Ingests** terminal sessions, logs, scripts, AI conversations, and git history
- **Extracts** reusable workflows and operational patterns
- **Indexes** them locally with semantic search
- **Retrieves** relevant playbooks in context
- **Generates** markdown and YAML playbooks for reuse

## Design Principles

| Principle | Meaning |
|---|---|
| Local-first | All data stays on your machine. No cloud upload. |
| Zero telemetry | No usage tracking, no analytics, no phoning home. |
| Deterministic | Same input always produces same output. |
| Composable | Every component has an explicit interface. |
| Trustworthy | Retrieval precision over recall. 3 great results over 50 mediocre ones. |

## Quickstart

```bash
# Install
pip install ewis[ml]

# Ingest a terminal session
ewis ingest terminal --session ./my-session.log

# Search for workflows
ewis search "deploy kubernetes rolling update"

# Generate a playbook
ewis playbook generate <workflow-id>
```

## Architecture

```
ewis/
├── core/          # Types, interfaces, errors, logging
├── config/        # Configuration system
├── storage/       # SQLite + filesystem backends
├── ingestion/     # Terminal, log, script, AI chat, git parsers
├── intelligence/  # Workflow extraction, grouping, ranking
├── retrieval/     # Vector indexing, semantic search, scoring
├── playbooks/     # Markdown, YAML, JSON generators
├── observability/ # Metrics, tracing, analytics
└── cli/           # Click-based CLI
```

## Development

```bash
# Install dev dependencies
pip install -e ".[dev,ml]"

# Run tests
pytest

# Type check
mypy ewis

# Lint
ruff check ewis
```

## Security

EWIS enforces:
- Secret redaction on all ingested content
- Workspace isolation
- No network calls during processing
- Path traversal prevention
- Explicit permission model for ingestion sources

## Status

| Phase | Status |
|---|---|
| Phase 1: Foundations | In Progress |
| Phase 2: Ingestion | Planned |
| Phase 3: Workflow Intelligence | Planned |
| Phase 4: Retrieval | Planned |
| Phase 5: Playbooks | Planned |
| Phase 6: Observability | Planned |
| Phase 7: Hardening | Planned |
| Phase 8: SDK + CLI Stabilization | Planned |
