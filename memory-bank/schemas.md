# Core Data Schemas

All schemas are defined as Pydantic v2 models in `ewis/core/types.py`.

---

## RawActivity

The atomic unit of ingestion. Everything that enters EWIS becomes a RawActivity first.

```python
class RawActivity(BaseModel):
    id: UUID                          # auto-generated
    activity_type: ActivityType       # enum (see below)
    source: str                       # origin: "bash", "/var/log/app.log", "git", etc.
    content: str                      # raw content (post-redaction)
    timestamp: datetime               # when the activity occurred
    metadata: dict[str, Any]          # arbitrary source-specific data
    workspace: str | None             # project/context scope
    session_id: str | None            # groups activities within a session
    redaction_status: RedactionStatus # "clean" | "redacted" | "pending"
```

**Constraints:**
- `content` max 1 MB (configurable via `IngestionConfig.max_content_bytes`)
- `source` must be non-empty
- `redaction_status` starts as `pending`, set to `clean` or `redacted` after processing

---

## WorkflowStep

A single step within an extracted workflow.

```python
class WorkflowStep(BaseModel):
    id: UUID
    sequence: int                # 1-based ordering within workflow
    activity_type: ActivityType
    content: str                 # the actual command/action
    intent: str                  # extracted purpose ("check service health")
    timestamp: datetime
    duration_ms: int | None      # measured execution time
    exit_code: int | None        # for terminal commands
    metadata: dict[str, Any]
```

---

## Workflow

A named, described sequence of steps with provenance.

```python
class Workflow(BaseModel):
    id: UUID
    name: str                        # short human name
    description: str                 # what this workflow accomplishes
    steps: list[WorkflowStep]
    status: WorkflowStatus           # "draft" | "validated" | "published" | "deprecated"
    confidence: ConfidenceLevel      # "low" | "medium" | "high" | "certain"
    tags: list[str]                  # for filtering and organization
    source_activities: list[UUID]    # provenance — which activities produced this
    created_at: datetime
    updated_at: datetime
    workspace: str | None
    metadata: dict[str, Any]
```

---

## WorkflowTemplate

A generalized workflow pattern with placeholders, derived from multiple Workflow instances.

```python
class WorkflowTemplate(BaseModel):
    id: UUID
    name: str
    description: str
    pattern: str                       # e.g. "deploy {service} to {environment}"
    steps: list[str]                   # generalized step descriptions
    parameters: dict[str, str]         # {"service": "the microservice name", ...}
    tags: list[str]
    source_workflows: list[UUID]       # which workflows this was derived from
    usage_count: int                   # how many times this template was used
    confidence: ConfidenceLevel
    created_at: datetime
    updated_at: datetime
```

---

## IngestionResult

Return value from any IActivityIngester.ingest() call.

```python
class IngestionResult(BaseModel):
    activity_id: UUID
    success: bool
    activity_type: ActivityType
    redacted: bool              # True if content was modified by redaction
    error: str | None           # error message if success=False
    warnings: list[str]         # non-fatal issues
    processing_ms: int          # ingestion latency
```

---

## RetrievalResult

A single ranked result from the retrieval system.

```python
class RetrievalResult(BaseModel):
    workflow_id: UUID
    workflow: Workflow
    score: float                 # 0.0–1.0 final composite score
    confidence: ConfidenceLevel  # derived from score
    explanation: str             # why this was returned
    matched_terms: list[str]     # keyword matches that contributed
```

---

## SearchQuery

Input to the retrieval system.

```python
class SearchQuery(BaseModel):
    query: str
    limit: int                       # default 5, max 50
    min_confidence: ConfidenceLevel  # filter threshold
    tags: list[str]                  # optional tag filters
    workspace: str | None            # None = cross-workspace
    activity_types: list[ActivityType]  # optional type filter
```

---

## OperationalContext

Contextual snapshot passed alongside a query to improve retrieval relevance.

```python
class OperationalContext(BaseModel):
    current_command: str | None      # what the user is about to run
    current_directory: str | None    # cwd
    recent_errors: list[str]         # last few error messages
    recent_commands: list[str]       # last few commands
    workspace: str | None
    tags: list[str]
```

---

## Enums

```python
class ActivityType(str, Enum):
    TERMINAL_COMMAND = "terminal_command"
    LOG_ENTRY = "log_entry"
    SCRIPT_EXECUTION = "script_execution"
    AI_CHAT = "ai_chat"
    GIT_COMMIT = "git_commit"
    GIT_DIFF = "git_diff"
    FILE_CHANGE = "file_change"
    ERROR_TRACE = "error_trace"
    BUILD_OUTPUT = "build_output"
    TEST_RUN = "test_run"
    DEPLOY_EVENT = "deploy_event"

class WorkflowStatus(str, Enum):
    DRAFT = "draft"
    VALIDATED = "validated"
    PUBLISHED = "published"
    DEPRECATED = "deprecated"

class ConfidenceLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CERTAIN = "certain"

class RedactionStatus(str, Enum):
    CLEAN = "clean"
    REDACTED = "redacted"
    PENDING = "pending"
```

---

## Storage Records (SQLAlchemy)

Defined in `ewis/storage/abstractions.py`. These are the ORM-mapped representations:

| Table | Key Columns | Indexes |
|---|---|---|
| `activities` | id, activity_type, source, content, timestamp, workspace, session_id, redaction_status, metadata | activity_type, timestamp, workspace |
| `workflows` | id, name, description, steps(JSON), status, confidence, tags(JSON), source_activities(JSON), created_at, updated_at, workspace, metadata | status, created_at, workspace |
| `workflow_templates` | id, name, description, pattern, steps(JSON), parameters(JSON), tags(JSON), source_workflows(JSON), usage_count, confidence, created_at, updated_at | (name) |
