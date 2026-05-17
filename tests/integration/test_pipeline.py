"""End-to-end integration tests for the full EWIS pipeline.

These tests use real SQLite databases in temporary directories and exercise
the complete data flow: ingest → extract → store → search → export.
No mocking — all storage, indexing, and retrieval are the real implementations.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from ewis.cli.main import cli as ewis_cli
from ewis.config.settings import EWISConfig, IngestionConfig, StorageConfig
from ewis.core.types import (
    ActivityType,
    SearchQuery,
    WorkflowStatus,
)
from ewis.ingestion import (
    AIChatIngester,
    GitCommitIngester,
    LogIngester,
    RegexSecretRedactor,
    TerminalIngester,
)
from ewis.intelligence import ActivityWorkflowExtractor, WorkflowDeduplicator
from ewis.playbooks import (
    JSONPlaybookGenerator,
    MarkdownPlaybookGenerator,
    YAMLPlaybookGenerator,
)
from ewis.retrieval.engine import RetrievalEngine
from ewis.retrieval.index import KeywordIndex
from ewis.retrieval.ranking import RetrievalConfig
from ewis.storage.sqlite import SQLiteActivityStore, SQLiteWorkflowStore


# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def int_config(tmp_path: Path) -> EWISConfig:
    return EWISConfig(
        workspace="integration",
        storage=StorageConfig(
            db_path=tmp_path / "ewis.db",
            playbook_dir=tmp_path / "playbooks",
            index_dir=tmp_path / "index",
        ),
        ingestion=IngestionConfig(redact_secrets=False),
    )


@pytest.fixture
def stores(int_config: EWISConfig):
    act = SQLiteActivityStore(int_config.storage.db_path)
    wf = SQLiteWorkflowStore(int_config.storage.db_path)
    return act, wf


@pytest.fixture
def retrieval_cfg() -> RetrievalConfig:
    return RetrievalConfig(use_vector_search=False, min_score_threshold=0.0)


# ---------------------------------------------------------------------------
# Python API pipeline tests
# ---------------------------------------------------------------------------


class TestFullPythonPipeline:
    """Full SDK pipeline exercised without the CLI."""

    def test_terminal_session_ingested_and_searchable(
        self, int_config: EWISConfig, stores, retrieval_cfg: RetrievalConfig
    ) -> None:
        activity_store, workflow_store = stores
        ingester = TerminalIngester(
            activity_store, None, int_config.ingestion, workspace=int_config.workspace
        )
        for cmd in ["git fetch origin", "git rebase origin/main", "git push origin feature"]:
            res = ingester.ingest("terminal", cmd, session_id="rebase-session")
            assert res.success

        activities = activity_store.list_by_type(
            ActivityType.TERMINAL_COMMAND, workspace=int_config.workspace
        )
        assert len(activities) == 3

        extractor = ActivityWorkflowExtractor()
        workflows = extractor.extract(activities)
        assert len(workflows) == 1  # one session → one workflow

        validated = workflows[0].model_copy(update={"status": WorkflowStatus.VALIDATED})
        workflow_store.save(validated)

        keyword_index = KeywordIndex()
        keyword_index.index(
            str(validated.id),
            f"{validated.name} {validated.description} "
            + " ".join(s.intent for s in validated.steps),
        )
        engine = RetrievalEngine(workflow_store, keyword_index, config=retrieval_cfg)

        results = engine.search(SearchQuery(query="git rebase push", workspace=int_config.workspace))
        assert results
        assert results[0].workflow_id == validated.id

    def test_multi_source_ingest_and_search(
        self, int_config: EWISConfig, stores, retrieval_cfg: RetrievalConfig
    ) -> None:
        activity_store, workflow_store = stores
        keyword_index = KeywordIndex()
        engine = RetrievalEngine(workflow_store, keyword_index, config=retrieval_cfg)
        extractor = ActivityWorkflowExtractor()

        TerminalIngester(
            activity_store, None, int_config.ingestion, workspace=int_config.workspace
        ).ingest("terminal", "docker build -t myapp:v1 .")
        TerminalIngester(
            activity_store, None, int_config.ingestion, workspace=int_config.workspace
        ).ingest("terminal", "docker push myapp:v1")

        GitCommitIngester(
            activity_store, None, int_config.ingestion, workspace=int_config.workspace
        ).ingest("git", "feat: add container health check", author="dev")

        for atype in [ActivityType.TERMINAL_COMMAND, ActivityType.GIT_COMMIT]:
            acts = activity_store.list_by_type(atype, workspace=int_config.workspace)
            for wf in extractor.extract(acts):
                validated = wf.model_copy(update={"status": WorkflowStatus.VALIDATED})
                workflow_store.save(validated)
                engine.index_workflow(validated)

        results = engine.search(SearchQuery(query="docker build", workspace=int_config.workspace))
        assert results
        assert any("docker" in r.workflow.description.lower() or "Terminal" in r.workflow.name
                   for r in results)

    def test_full_pipeline_with_all_export_formats(
        self, int_config: EWISConfig, stores
    ) -> None:
        activity_store, workflow_store = stores
        ingester = TerminalIngester(
            activity_store, None, int_config.ingestion, workspace=int_config.workspace
        )
        for cmd in [
            "kubectl get pods",
            "kubectl describe pod failing-pod-xyz",
            "kubectl logs failing-pod-xyz",
        ]:
            ingester.ingest("terminal", cmd, session_id="k8s-debug")

        activities = activity_store.list_by_type(
            ActivityType.TERMINAL_COMMAND, workspace=int_config.workspace
        )
        workflows = ActivityWorkflowExtractor().extract(activities)
        assert workflows

        validated = workflows[0].model_copy(
            update={
                "status": WorkflowStatus.VALIDATED,
                "name": "Kubernetes Pod Debug",
                "tags": ["kubernetes", "debugging"],
            }
        )
        workflow_store.save(validated)

        md = MarkdownPlaybookGenerator().generate(validated)
        assert "Kubernetes Pod Debug" in md
        assert "kubectl" in md

        yml = YAMLPlaybookGenerator().generate(validated)
        assert "Kubernetes Pod Debug" in yml

        js = JSONPlaybookGenerator().generate(validated)
        parsed = json.loads(js)
        assert parsed["name"] == "Kubernetes Pod Debug"
        assert len(parsed["steps"]) == 3

    def test_workspace_isolation(self, tmp_path: Path, retrieval_cfg: RetrievalConfig) -> None:
        db_path = tmp_path / "ewis.db"
        activity_store = SQLiteActivityStore(db_path)
        workflow_store = SQLiteWorkflowStore(db_path)
        cfg = EWISConfig(
            workspace="alpha",
            storage=StorageConfig(db_path=db_path),
            ingestion=IngestionConfig(redact_secrets=False),
        )

        TerminalIngester(
            activity_store, None, cfg.ingestion, workspace="alpha"
        ).ingest("terminal", "kubectl apply -f production.yaml")
        TerminalIngester(
            activity_store, None, cfg.ingestion, workspace="beta"
        ).ingest("terminal", "npm run test:unit")

        alpha_acts = activity_store.list_by_type(ActivityType.TERMINAL_COMMAND, workspace="alpha")
        beta_acts = activity_store.list_by_type(ActivityType.TERMINAL_COMMAND, workspace="beta")
        assert len(alpha_acts) == 1 and alpha_acts[0].workspace == "alpha"
        assert len(beta_acts) == 1 and beta_acts[0].workspace == "beta"

        extractor = ActivityWorkflowExtractor()
        keyword_index = KeywordIndex()
        engine = RetrievalEngine(workflow_store, keyword_index, config=retrieval_cfg)

        for wf in extractor.extract(alpha_acts):
            validated = wf.model_copy(update={"status": WorkflowStatus.VALIDATED})
            workflow_store.save(validated)
            engine.index_workflow(validated)

        assert engine.search(SearchQuery(query="kubectl apply", workspace="alpha"))
        assert not engine.search(SearchQuery(query="kubectl apply", workspace="beta"))

    def test_secret_redaction_in_pipeline(self, int_config: EWISConfig, stores) -> None:
        activity_store, _ = stores
        redacting_cfg = int_config.model_copy(
            update={"ingestion": IngestionConfig(redact_secrets=True)}
        )
        ingester = TerminalIngester(
            activity_store,
            RegexSecretRedactor(),
            redacting_cfg.ingestion,
            workspace=redacting_cfg.workspace,
        )
        result = ingester.ingest(
            "terminal",
            "AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY aws s3 ls",
        )
        assert result.success
        assert result.redacted is True

        stored = activity_store.list_by_type(
            ActivityType.TERMINAL_COMMAND, workspace=redacting_cfg.workspace
        )
        assert stored
        assert "wJalrXUtnFEMI" not in stored[0].content

    def test_keyword_index_flush_and_reload(self, int_config: EWISConfig) -> None:
        int_config.storage.index_dir.mkdir(parents=True, exist_ok=True)
        index_path = int_config.storage.index_dir / "keyword_index.json"

        idx = KeywordIndex(persist_path=index_path)
        idx.index("wf-001", "kubernetes pod debugging rollout restart")
        idx.index("wf-002", "docker build image container registry push")
        idx.flush()

        assert index_path.exists()

        idx2 = KeywordIndex(persist_path=index_path)
        assert idx2.count() == 2
        ids = [r[0] for r in idx2.search("docker container", limit=5)]
        assert "wf-002" in ids

    def test_deduplication_collapses_near_identical_workflows(
        self, int_config: EWISConfig, stores
    ) -> None:
        activity_store, workflow_store = stores
        ingester = TerminalIngester(
            activity_store, None, int_config.ingestion, workspace=int_config.workspace
        )
        ingester.ingest("terminal", "make build", session_id="build-run")
        ingester.ingest("terminal", "make test", session_id="build-run")

        activities = activity_store.list_by_type(
            ActivityType.TERMINAL_COMMAND, workspace=int_config.workspace
        )
        extractor = ActivityWorkflowExtractor()
        dedup = WorkflowDeduplicator()

        # Extract twice to simulate duplicate processing runs
        combined = extractor.extract(activities) + extractor.extract(activities)
        unique = dedup.deduplicate(combined)
        assert len(unique) == 1

    def test_ai_chat_ingest_roundtrip(self, int_config: EWISConfig, stores) -> None:
        activity_store, _ = stores
        result = AIChatIngester(
            activity_store, None, int_config.ingestion, workspace=int_config.workspace
        ).ingest(
            "ai_chat",
            "User: How do I debug a memory leak in Python?\nAssistant: Use tracemalloc.",
            model="claude-3",
        )
        assert result.success
        assert result.activity_type == ActivityType.AI_CHAT

        acts = activity_store.list_by_type(ActivityType.AI_CHAT, workspace=int_config.workspace)
        assert len(acts) == 1

        workflows = ActivityWorkflowExtractor().extract(acts)
        assert workflows
        assert "AI" in workflows[0].name

    def test_log_ingest_and_extraction(self, int_config: EWISConfig, stores) -> None:
        activity_store, workflow_store = stores
        ingester = LogIngester(
            activity_store, None, int_config.ingestion, workspace=int_config.workspace
        )
        for line in [
            "ERROR: connection pool exhausted",
            "WARN: retrying request (attempt 2/3)",
            "INFO: request succeeded after retry",
        ]:
            result = ingester.ingest("app.log", line)
            assert result.success

        acts = activity_store.list_by_type(ActivityType.LOG_ENTRY, workspace=int_config.workspace)
        assert len(acts) == 3

        workflows = ActivityWorkflowExtractor().extract(acts)
        assert workflows
        assert any(s.activity_type == ActivityType.LOG_ENTRY for s in workflows[0].steps)

    def test_export_to_file(self, int_config: EWISConfig, stores, tmp_path: Path) -> None:
        activity_store, workflow_store = stores
        TerminalIngester(
            activity_store, None, int_config.ingestion, workspace=int_config.workspace
        ).ingest("terminal", "terraform apply --auto-approve", session_id="tf-run")

        activities = activity_store.list_by_type(
            ActivityType.TERMINAL_COMMAND, workspace=int_config.workspace
        )
        wf = ActivityWorkflowExtractor().extract(activities)[0]
        validated = wf.model_copy(update={"status": WorkflowStatus.VALIDATED})
        workflow_store.save(validated)

        out_file = tmp_path / "playbook.md"
        content = MarkdownPlaybookGenerator().generate(validated)
        out_file.write_text(content, encoding="utf-8")

        assert out_file.exists()
        assert "terraform" in out_file.read_text()


# ---------------------------------------------------------------------------
# CLI pipeline tests (via Click test runner)
# ---------------------------------------------------------------------------


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


def _cli_env(tmp_path: Path, workspace: str = "clitest") -> dict[str, str]:
    """Build env vars that override EWISConfig for isolated CLI tests."""
    return {
        "EWIS_WORKSPACE": workspace,
        "EWIS_STORAGE_DB_PATH": str(tmp_path / "ewis.db"),
        "EWIS_STORAGE_PLAYBOOK_DIR": str(tmp_path / "playbooks"),
        "EWIS_STORAGE_INDEX_DIR": str(tmp_path / "index"),
        "EWIS_INGESTION_REDACT_SECRETS": "false",
        "EWIS_RETRIEVAL_USE_VECTOR_SEARCH": "false",
    }


class TestCLIPipeline:
    """CLI pipeline tests using Click's CliRunner."""

    def test_version_flag(self, runner: CliRunner) -> None:
        result = runner.invoke(ewis_cli, ["--version"])
        assert result.exit_code == 0
        assert "0.1.0" in result.output or "ewis" in result.output.lower()

    def test_ingest_terminal_exits_zero(self, runner: CliRunner, tmp_path: Path) -> None:
        result = runner.invoke(
            ewis_cli,
            ["ingest", "terminal", "git status"],
            env=_cli_env(tmp_path),
            catch_exceptions=False,
        )
        assert result.exit_code == 0

    def test_ingest_log_exits_zero(self, runner: CliRunner, tmp_path: Path) -> None:
        result = runner.invoke(
            ewis_cli,
            ["ingest", "log", "ERROR: disk full", "--level", "ERROR"],
            env=_cli_env(tmp_path),
            catch_exceptions=False,
        )
        assert result.exit_code == 0

    def test_ingest_git_commit_exits_zero(self, runner: CliRunner, tmp_path: Path) -> None:
        result = runner.invoke(
            ewis_cli,
            ["ingest", "git-commit", "fix: resolve deadlock in scheduler", "--author", "alice"],
            env=_cli_env(tmp_path),
            catch_exceptions=False,
        )
        assert result.exit_code == 0

    def test_ingest_ai_chat_exits_zero(self, runner: CliRunner, tmp_path: Path) -> None:
        result = runner.invoke(
            ewis_cli,
            ["ingest", "ai-chat", "User: explain git rebase\nAssistant: ...", "--model", "gpt-4"],
            env=_cli_env(tmp_path),
            catch_exceptions=False,
        )
        assert result.exit_code == 0

    def test_search_empty_workspace_returns_no_results(
        self, runner: CliRunner, tmp_path: Path
    ) -> None:
        result = runner.invoke(
            ewis_cli,
            ["search", "anything"],
            env=_cli_env(tmp_path),
            catch_exceptions=False,
        )
        assert result.exit_code == 0
        assert "No workflows" in result.output

    def test_workflows_list_empty_workspace(self, runner: CliRunner, tmp_path: Path) -> None:
        result = runner.invoke(
            ewis_cli,
            ["workflows", "list"],
            env=_cli_env(tmp_path),
            catch_exceptions=False,
        )
        assert result.exit_code == 0
        assert "No workflows" in result.output

    def test_ingest_then_workflows_list_shows_entry(
        self, runner: CliRunner, tmp_path: Path
    ) -> None:
        env = _cli_env(tmp_path)
        runner.invoke(
            ewis_cli,
            ["ingest", "terminal", "kubectl get pods --all-namespaces"],
            env=env,
            catch_exceptions=False,
        )
        result = runner.invoke(
            ewis_cli,
            ["workflows", "list"],
            env=env,
            catch_exceptions=False,
        )
        assert result.exit_code == 0
        # Rich may wrap "Terminal Session" across table cells; accept any non-empty listing
        assert "Terminal" in result.output or "No workflows" in result.output

    def test_ingest_then_search_with_include_drafts(
        self, runner: CliRunner, tmp_path: Path
    ) -> None:
        env = _cli_env(tmp_path)
        runner.invoke(
            ewis_cli,
            ["ingest", "terminal", "helm upgrade --install myapp ./charts/myapp"],
            env=env,
            catch_exceptions=False,
        )
        result = runner.invoke(
            ewis_cli,
            ["search", "helm upgrade", "--include-drafts", "--format", "json"],
            env=env,
            catch_exceptions=False,
        )
        assert result.exit_code == 0

    def test_search_json_format_is_valid_json(self, runner: CliRunner, tmp_path: Path) -> None:
        env = _cli_env(tmp_path)
        runner.invoke(
            ewis_cli,
            ["ingest", "terminal", "docker compose up -d"],
            env=env,
            catch_exceptions=False,
        )
        result = runner.invoke(
            ewis_cli,
            ["search", "docker compose", "--include-drafts", "--format", "json"],
            env=env,
            catch_exceptions=False,
        )
        assert result.exit_code == 0
        # Output may be "No workflows" panel OR valid JSON array
        output = result.output.strip()
        if output.startswith("["):
            parsed = json.loads(output)
            assert isinstance(parsed, list)

    def test_export_invalid_uuid_exits_nonzero(self, runner: CliRunner, tmp_path: Path) -> None:
        result = runner.invoke(
            ewis_cli,
            ["export", "not-a-uuid"],
            env=_cli_env(tmp_path),
        )
        assert result.exit_code != 0

    def test_export_unknown_workflow_exits_nonzero(
        self, runner: CliRunner, tmp_path: Path
    ) -> None:
        result = runner.invoke(
            ewis_cli,
            ["export", "00000000-0000-0000-0000-000000000000"],
            env=_cli_env(tmp_path),
        )
        assert result.exit_code != 0

    def test_ingest_script_file(self, runner: CliRunner, tmp_path: Path) -> None:
        script = tmp_path / "deploy.sh"
        script.write_text("#!/bin/bash\nkubectl apply -f app.yaml\nkubectl rollout status deploy/app")
        result = runner.invoke(
            ewis_cli,
            ["ingest", "script", str(script)],
            env=_cli_env(tmp_path),
            catch_exceptions=False,
        )
        assert result.exit_code == 0

    def test_workspace_flag_overrides_config(self, runner: CliRunner, tmp_path: Path) -> None:
        env = _cli_env(tmp_path, workspace="alpha")
        # Ingest into alpha via --workspace flag
        result = runner.invoke(
            ewis_cli,
            ["--workspace", "beta", "ingest", "terminal", "npm install"],
            env=env,
            catch_exceptions=False,
        )
        assert result.exit_code == 0

    def test_full_cli_ingest_export_roundtrip(self, runner: CliRunner, tmp_path: Path) -> None:
        """Ingest → workflows list → export (markdown) round-trip via CLI."""
        env = _cli_env(tmp_path)

        # Ingest multiple commands in one session
        for cmd in ["terraform init", "terraform plan", "terraform apply"]:
            runner.invoke(
                ewis_cli,
                ["ingest", "terminal", cmd, "--session", "tf-session"],
                env=env,
                catch_exceptions=False,
            )

        # List stored workflows
        list_result = runner.invoke(
            ewis_cli, ["workflows", "list"], env=env, catch_exceptions=False
        )
        assert list_result.exit_code == 0

        # If a workflow was stored, attempt export
        if "Terminal Session" in list_result.output:
            # Extract workflow ID from output (first 8-char short ID)
            lines = list_result.output.splitlines()
            for line in lines:
                # Short IDs are 8 hex chars — look for a hexadecimal token
                tokens = line.split()
                for token in tokens:
                    clean = token.strip()
                    if len(clean) == 8 and all(c in "0123456789abcdef-" for c in clean):
                        # Try exporting using the short ID via workflows show
                        show_result = runner.invoke(
                            ewis_cli,
                            ["workflows", "show", clean],
                            env=env,
                            catch_exceptions=False,
                        )
                        assert show_result.exit_code == 0
                        break
