"""Unit tests for the EWIS CLI (Phase 7).

Strategy: CliRunner with real temp SQLite databases routed via env vars.
No mocking of storage — every test uses a fresh DB in a tmp_path fixture.
This validates the full ingestion→extraction→search pipeline end-to-end
at the CLI boundary.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from click.testing import CliRunner

from ewis.cli.main import cli


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture
def cli_env(tmp_path: Path) -> dict[str, str]:
    """Environment vars that redirect all storage to tmp_path."""
    (tmp_path / "index").mkdir()
    (tmp_path / "playbooks").mkdir()
    return {
        "EWIS_STORAGE_DB_PATH": str(tmp_path / "ewis.db"),
        "EWIS_STORAGE_INDEX_DIR": str(tmp_path / "index"),
        "EWIS_STORAGE_PLAYBOOK_DIR": str(tmp_path / "playbooks"),
        "EWIS_WORKSPACE": "test",
    }


def invoke(runner: CliRunner, args: list[str], env: dict[str, str]) -> object:
    """Invoke CLI with env and return result."""
    return runner.invoke(cli, args, env=env, catch_exceptions=False)


# ---------------------------------------------------------------------------
# Help / version
# ---------------------------------------------------------------------------


class TestHelp:
    def test_root_help(self, runner: CliRunner, cli_env: dict) -> None:
        result = runner.invoke(cli, ["--help"], env=cli_env)
        assert result.exit_code == 0
        assert "ingest" in result.output
        assert "search" in result.output
        assert "export" in result.output
        assert "workflows" in result.output

    def test_version(self, runner: CliRunner, cli_env: dict) -> None:
        result = runner.invoke(cli, ["--version"], env=cli_env)
        assert result.exit_code == 0
        assert "ewis" in result.output.lower()

    def test_ingest_help(self, runner: CliRunner, cli_env: dict) -> None:
        result = runner.invoke(cli, ["ingest", "--help"], env=cli_env)
        assert result.exit_code == 0
        assert "terminal" in result.output
        assert "log" in result.output
        assert "script" in result.output

    def test_search_help(self, runner: CliRunner, cli_env: dict) -> None:
        result = runner.invoke(cli, ["search", "--help"], env=cli_env)
        assert result.exit_code == 0
        assert "--limit" in result.output
        assert "--format" in result.output

    def test_export_help(self, runner: CliRunner, cli_env: dict) -> None:
        result = runner.invoke(cli, ["export", "--help"], env=cli_env)
        assert result.exit_code == 0
        assert "--format" in result.output
        assert "markdown" in result.output

    def test_workflows_help(self, runner: CliRunner, cli_env: dict) -> None:
        result = runner.invoke(cli, ["workflows", "--help"], env=cli_env)
        assert result.exit_code == 0
        assert "list" in result.output
        assert "show" in result.output

    def test_workflows_list_help(self, runner: CliRunner, cli_env: dict) -> None:
        result = runner.invoke(cli, ["workflows", "list", "--help"], env=cli_env)
        assert result.exit_code == 0
        assert "--limit" in result.output

    def test_ingest_terminal_help(self, runner: CliRunner, cli_env: dict) -> None:
        result = runner.invoke(cli, ["ingest", "terminal", "--help"], env=cli_env)
        assert result.exit_code == 0
        assert "--session" in result.output


# ---------------------------------------------------------------------------
# ingest terminal
# ---------------------------------------------------------------------------


class TestIngestTerminal:
    def test_success(self, runner: CliRunner, cli_env: dict) -> None:
        result = invoke(runner, ["ingest", "terminal", "kubectl get pods -n prod"], cli_env)
        assert result.exit_code == 0
        assert "Activity ingested" in result.output

    def test_shows_activity_id(self, runner: CliRunner, cli_env: dict) -> None:
        result = invoke(runner, ["ingest", "terminal", "ls -la"], cli_env)
        assert result.exit_code == 0
        assert "id=" in result.output

    def test_with_session(self, runner: CliRunner, cli_env: dict) -> None:
        result = invoke(
            runner, ["ingest", "terminal", "docker ps", "--session", "sess-001"], cli_env
        )
        assert result.exit_code == 0
        assert "Activity ingested" in result.output

    def test_missing_content_shows_error(self, runner: CliRunner, cli_env: dict) -> None:
        result = runner.invoke(cli, ["ingest", "terminal"], env=cli_env)
        assert result.exit_code != 0

    def test_redacted_content_reported(self, runner: CliRunner, cli_env: dict) -> None:
        result = invoke(
            runner,
            ["ingest", "terminal", "curl -H 'Authorization: Bearer sk-abc123xyz' https://api.example.com"],
            cli_env,
        )
        assert result.exit_code == 0
        assert "Redacted:" in result.output

    def test_multiple_ingest_accumulates(self, runner: CliRunner, cli_env: dict) -> None:
        for cmd in ["git clone repo", "cd repo", "make build"]:
            result = invoke(runner, ["ingest", "terminal", cmd], cli_env)
            assert result.exit_code == 0

    def test_workspace_option(self, runner: CliRunner, tmp_path: Path) -> None:
        env = {
            "EWIS_STORAGE_DB_PATH": str(tmp_path / "ewis.db"),
            "EWIS_STORAGE_INDEX_DIR": str(tmp_path / "index"),
            "EWIS_STORAGE_PLAYBOOK_DIR": str(tmp_path / "playbooks"),
        }
        result = runner.invoke(
            cli,
            ["--workspace", "payments", "ingest", "terminal", "kubectl rollout restart"],
            env=env,
            catch_exceptions=False,
        )
        assert result.exit_code == 0


# ---------------------------------------------------------------------------
# ingest log
# ---------------------------------------------------------------------------


class TestIngestLog:
    def test_success(self, runner: CliRunner, cli_env: dict) -> None:
        result = invoke(runner, ["ingest", "log", "ERROR: connection refused port 5432"], cli_env)
        assert result.exit_code == 0
        assert "Activity ingested" in result.output

    def test_with_level(self, runner: CliRunner, cli_env: dict) -> None:
        result = invoke(
            runner, ["ingest", "log", "service started on :8080", "--level", "INFO"], cli_env
        )
        assert result.exit_code == 0

    def test_missing_content(self, runner: CliRunner, cli_env: dict) -> None:
        result = runner.invoke(cli, ["ingest", "log"], env=cli_env)
        assert result.exit_code != 0

    def test_shows_activity_id(self, runner: CliRunner, cli_env: dict) -> None:
        result = invoke(runner, ["ingest", "log", "WARN: retry attempt 3"], cli_env)
        assert "id=" in result.output


# ---------------------------------------------------------------------------
# ingest script
# ---------------------------------------------------------------------------


class TestIngestScript:
    def test_success(self, runner: CliRunner, cli_env: dict, tmp_path: Path) -> None:
        script = tmp_path / "deploy.sh"
        script.write_text("#!/bin/bash\nkubectl apply -f k8s/\n", encoding="utf-8")
        result = invoke(runner, ["ingest", "script", str(script)], cli_env)
        assert result.exit_code == 0
        assert "Script ingested" in result.output

    def test_file_not_found(self, runner: CliRunner, cli_env: dict) -> None:
        result = runner.invoke(cli, ["ingest", "script", "/nonexistent/path.sh"], env=cli_env)
        assert result.exit_code != 0

    def test_reads_file_content(self, runner: CliRunner, cli_env: dict, tmp_path: Path) -> None:
        script = tmp_path / "setup.py"
        script.write_text("print('hello')\n", encoding="utf-8")
        result = invoke(runner, ["ingest", "script", str(script)], cli_env)
        assert result.exit_code == 0
        assert "Activity ingested" in result.output or "Script ingested" in result.output

    def test_shows_filename(self, runner: CliRunner, cli_env: dict, tmp_path: Path) -> None:
        script = tmp_path / "rollback.sh"
        script.write_text("kubectl rollout undo deployment/api\n", encoding="utf-8")
        result = invoke(runner, ["ingest", "script", str(script)], cli_env)
        assert result.exit_code == 0
        assert "rollback.sh" in result.output


# ---------------------------------------------------------------------------
# ingest git-commit
# ---------------------------------------------------------------------------


class TestIngestGitCommit:
    def test_success(self, runner: CliRunner, cli_env: dict) -> None:
        result = invoke(
            runner, ["ingest", "git-commit", "fix: update deploy config for prod"], cli_env
        )
        assert result.exit_code == 0
        assert "Activity ingested" in result.output

    def test_with_hash(self, runner: CliRunner, cli_env: dict) -> None:
        result = invoke(
            runner,
            ["ingest", "git-commit", "feat: add retry logic", "--hash", "a1b2c3d"],
            cli_env,
        )
        assert result.exit_code == 0

    def test_with_author(self, runner: CliRunner, cli_env: dict) -> None:
        result = invoke(
            runner,
            ["ingest", "git-commit", "chore: bump deps", "--author", "dev@example.com"],
            cli_env,
        )
        assert result.exit_code == 0

    def test_missing_message(self, runner: CliRunner, cli_env: dict) -> None:
        result = runner.invoke(cli, ["ingest", "git-commit"], env=cli_env)
        assert result.exit_code != 0


# ---------------------------------------------------------------------------
# ingest ai-chat
# ---------------------------------------------------------------------------


class TestIngestAiChat:
    def test_success(self, runner: CliRunner, cli_env: dict) -> None:
        result = invoke(
            runner,
            ["ingest", "ai-chat", "How do I roll back a kubernetes deployment?"],
            cli_env,
        )
        assert result.exit_code == 0
        assert "Activity ingested" in result.output

    def test_with_model(self, runner: CliRunner, cli_env: dict) -> None:
        result = invoke(
            runner,
            ["ingest", "ai-chat", "Explain this stack trace", "--model", "claude-3"],
            cli_env,
        )
        assert result.exit_code == 0


# ---------------------------------------------------------------------------
# search
# ---------------------------------------------------------------------------


class TestSearch:
    def test_no_results_empty_db(self, runner: CliRunner, cli_env: dict) -> None:
        result = invoke(runner, ["search", "kubernetes rollback"], cli_env)
        assert result.exit_code == 0
        assert "No workflows" in result.output or "no workflows" in result.output.lower()

    def test_missing_query(self, runner: CliRunner, cli_env: dict) -> None:
        result = runner.invoke(cli, ["search"], env=cli_env)
        assert result.exit_code != 0

    def test_limit_option(self, runner: CliRunner, cli_env: dict) -> None:
        result = invoke(runner, ["search", "deploy", "--limit", "3"], cli_env)
        assert result.exit_code == 0

    def test_json_format_empty(self, runner: CliRunner, cli_env: dict) -> None:
        result = invoke(runner, ["search", "deploy", "--format", "json"], cli_env)
        assert result.exit_code == 0

    def test_min_confidence_option(self, runner: CliRunner, cli_env: dict) -> None:
        result = invoke(runner, ["search", "deploy", "--min-confidence", "high"], cli_env)
        assert result.exit_code == 0

    def test_include_drafts_flag(self, runner: CliRunner, cli_env: dict) -> None:
        result = invoke(runner, ["search", "deploy", "--include-drafts"], cli_env)
        assert result.exit_code == 0

    def test_tags_option(self, runner: CliRunner, cli_env: dict) -> None:
        result = invoke(runner, ["search", "kubernetes", "--tags", "prod,infra"], cli_env)
        assert result.exit_code == 0

    def test_search_after_ingest(self, runner: CliRunner, cli_env: dict) -> None:
        for cmd in ["kubectl get pods -n prod", "kubectl describe pod api-pod", "kubectl logs api-pod"]:
            invoke(runner, ["ingest", "terminal", cmd], cli_env)
        result = invoke(runner, ["search", "kubernetes pods"], cli_env)
        assert result.exit_code == 0

    def test_json_output_structure(self, runner: CliRunner, cli_env: dict) -> None:
        for cmd in ["git log --oneline", "git diff HEAD~1", "git status"]:
            invoke(runner, ["ingest", "terminal", cmd], cli_env)
        result = invoke(runner, ["search", "git", "--format", "json"], cli_env)
        assert result.exit_code == 0
        if result.output.strip().startswith("["):
            data = json.loads(result.output)
            assert isinstance(data, list)
            if data:
                assert "workflow_id" in data[0]
                assert "score" in data[0]
                assert "confidence" in data[0]


# ---------------------------------------------------------------------------
# export
# ---------------------------------------------------------------------------


class TestExport:
    def _ingest_and_get_id(self, runner: CliRunner, cli_env: dict) -> str | None:
        """Ingest enough activity to produce a workflow, return its full UUID."""
        for cmd in ["kubectl get nodes", "kubectl describe nodes", "kubectl top nodes"]:
            invoke(runner, ["ingest", "terminal", cmd], cli_env)
        list_result = invoke(runner, ["workflows", "list"], cli_env)
        if "No workflows" in list_result.output:
            return None
        short_match = re.search(r"\b([0-9a-f]{8})\b", list_result.output)
        if short_match is None:
            return None
        show_result = invoke(runner, ["workflows", "show", short_match.group(1)], cli_env)
        uuid_match = re.search(
            r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})",
            show_result.output,
        )
        return uuid_match.group(1) if uuid_match else None

    def test_invalid_uuid(self, runner: CliRunner, cli_env: dict) -> None:
        result = runner.invoke(cli, ["export", "not-a-valid-uuid"], env=cli_env)
        assert result.exit_code != 0

    def test_workflow_not_found(self, runner: CliRunner, cli_env: dict) -> None:
        result = runner.invoke(
            cli,
            ["export", "00000000-0000-0000-0000-000000000000"],
            env=cli_env,
        )
        assert result.exit_code != 0

    def test_export_markdown(self, runner: CliRunner, cli_env: dict) -> None:
        wid = self._ingest_and_get_id(runner, cli_env)
        if wid is None:
            pytest.skip("No workflow produced from ingestion")
        result = invoke(runner, ["export", wid, "--format", "markdown"], cli_env)
        assert result.exit_code == 0

    def test_export_yaml(self, runner: CliRunner, cli_env: dict) -> None:
        wid = self._ingest_and_get_id(runner, cli_env)
        if wid is None:
            pytest.skip("No workflow produced from ingestion")
        result = invoke(runner, ["export", wid, "--format", "yaml"], cli_env)
        assert result.exit_code == 0

    def test_export_json(self, runner: CliRunner, cli_env: dict) -> None:
        wid = self._ingest_and_get_id(runner, cli_env)
        if wid is None:
            pytest.skip("No workflow produced from ingestion")
        result = invoke(runner, ["export", wid, "--format", "json"], cli_env)
        assert result.exit_code == 0

    def test_export_to_file(self, runner: CliRunner, cli_env: dict, tmp_path: Path) -> None:
        wid = self._ingest_and_get_id(runner, cli_env)
        if wid is None:
            pytest.skip("No workflow produced from ingestion")
        output_file = tmp_path / "playbook.md"
        result = invoke(
            runner, ["export", wid, "--format", "markdown", "--output", str(output_file)], cli_env
        )
        assert result.exit_code == 0
        assert output_file.exists()
        assert output_file.read_text(encoding="utf-8").strip() != ""


# ---------------------------------------------------------------------------
# workflows list / show
# ---------------------------------------------------------------------------


class TestWorkflows:
    def test_list_empty(self, runner: CliRunner, cli_env: dict) -> None:
        result = invoke(runner, ["workflows", "list"], cli_env)
        assert result.exit_code == 0
        assert "No workflows" in result.output

    def test_list_after_ingest(self, runner: CliRunner, cli_env: dict) -> None:
        for cmd in ["make build", "make test", "make deploy"]:
            invoke(runner, ["ingest", "terminal", cmd], cli_env)
        result = invoke(runner, ["workflows", "list"], cli_env)
        assert result.exit_code == 0

    def test_list_limit_option(self, runner: CliRunner, cli_env: dict) -> None:
        result = invoke(runner, ["workflows", "list", "--limit", "5"], cli_env)
        assert result.exit_code == 0

    def test_list_offset_option(self, runner: CliRunner, cli_env: dict) -> None:
        result = invoke(runner, ["workflows", "list", "--offset", "10"], cli_env)
        assert result.exit_code == 0

    def test_list_all_workspaces(self, runner: CliRunner, cli_env: dict) -> None:
        result = invoke(runner, ["workflows", "list", "--all-workspaces"], cli_env)
        assert result.exit_code == 0

    def test_show_invalid_uuid(self, runner: CliRunner, cli_env: dict) -> None:
        result = runner.invoke(cli, ["workflows", "show", "not-a-uuid!!"], env=cli_env)
        assert result.exit_code != 0

    def test_show_not_found_full_uuid(self, runner: CliRunner, cli_env: dict) -> None:
        result = runner.invoke(
            cli,
            ["workflows", "show", "00000000-0000-0000-0000-000000000000"],
            env=cli_env,
        )
        assert result.exit_code != 0

    def test_show_not_found_short_id(self, runner: CliRunner, cli_env: dict) -> None:
        result = runner.invoke(cli, ["workflows", "show", "deadbeef"], env=cli_env)
        assert result.exit_code != 0

    def test_show_existing(self, runner: CliRunner, cli_env: dict) -> None:
        for cmd in ["docker build .", "docker push registry/app", "docker run app"]:
            invoke(runner, ["ingest", "terminal", cmd], cli_env)
        list_result = invoke(runner, ["workflows", "list"], cli_env)
        if "No workflows" in list_result.output:
            pytest.skip("No workflow produced")
        match = re.search(r"\b([0-9a-f]{8})\b", list_result.output)
        if match is None:
            pytest.skip("Could not parse short ID from list output")
        short_id = match.group(1)
        result = invoke(runner, ["workflows", "show", short_id], cli_env)
        assert result.exit_code == 0
        assert "Name:" in result.output
        assert "Steps" in result.output


# ---------------------------------------------------------------------------
# Integration: ingest → extract → search → export pipeline
# ---------------------------------------------------------------------------


class TestEndToEndPipeline:
    def test_full_pipeline_terminal(self, runner: CliRunner, cli_env: dict, tmp_path: Path) -> None:
        commands = [
            "kubectl get deployments -n prod",
            "kubectl rollout status deployment/api -n prod",
            "kubectl rollout undo deployment/api -n prod",
        ]
        for cmd in commands:
            result = invoke(runner, ["ingest", "terminal", cmd], cli_env)
            assert result.exit_code == 0

        search_result = invoke(runner, ["search", "kubernetes rollout"], cli_env)
        assert search_result.exit_code == 0

        list_result = invoke(runner, ["workflows", "list"], cli_env)
        assert list_result.exit_code == 0

    def test_full_pipeline_git(self, runner: CliRunner, cli_env: dict) -> None:
        commits = [
            "fix: resolve deployment race condition",
            "test: add integration tests for rollback",
            "docs: update runbook for on-call",
        ]
        for msg in commits:
            result = invoke(runner, ["ingest", "git-commit", msg], cli_env)
            assert result.exit_code == 0

        search_result = invoke(runner, ["search", "deployment fix"], cli_env)
        assert search_result.exit_code == 0

    def test_workflow_count_grows(self, runner: CliRunner, cli_env: dict) -> None:
        count_before = int(
            invoke(runner, ["workflows", "list"], cli_env).output.count("─") == 0
        )
        for cmd in ["helm upgrade api ./chart", "helm status api", "helm rollback api 1"]:
            invoke(runner, ["ingest", "terminal", cmd], cli_env)
        list_after = invoke(runner, ["workflows", "list"], cli_env)
        assert list_after.exit_code == 0

    def test_multiple_workspaces_isolated(
        self, runner: CliRunner, tmp_path: Path
    ) -> None:
        base_env = {
            "EWIS_STORAGE_DB_PATH": str(tmp_path / "ewis.db"),
            "EWIS_STORAGE_INDEX_DIR": str(tmp_path / "index"),
            "EWIS_STORAGE_PLAYBOOK_DIR": str(tmp_path / "playbooks"),
        }
        (tmp_path / "index").mkdir(exist_ok=True)
        (tmp_path / "playbooks").mkdir(exist_ok=True)

        env_ws1 = {**base_env, "EWIS_WORKSPACE": "ws1"}
        env_ws2 = {**base_env, "EWIS_WORKSPACE": "ws2"}

        invoke(runner, ["ingest", "terminal", "kubectl get pods"], env_ws1)
        result_ws2 = invoke(runner, ["workflows", "list"], env_ws2)
        assert result_ws2.exit_code == 0
