"""Unit tests for Phase 2 — Ingestion Layer.

Coverage:
- RegexSecretRedactor: all built-in patterns, detect(), custom patterns, edge cases
- BaseIngester (via TerminalIngester): size limit, redaction, skip patterns,
  workspace propagation, store persistence, timing, empty-source guard
- TerminalIngester: can_handle, metadata, zsh timestamp
- LogIngester: can_handle, JSON parsing, plain-text parsing, level normalization,
  timestamp extraction
- ScriptIngester: can_handle, language detection, shebang, line stats
- AIChatIngester: can_handle, structured JSON, plain-text role detection
- GitCommitIngester: can_handle, hash/author/date extraction
- GitDiffIngester: can_handle, file/hunk/diff-stat extraction
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

import pytest

from ewis.config.settings import IngestionConfig
from ewis.core.errors import ContentSizeError, RedactionError
from ewis.core.interfaces import IActivityStore, ISecretRedactor
from ewis.core.types import ActivityType, RawActivity, RedactionStatus
from ewis.ingestion import (
    AIChatIngester,
    GitCommitIngester,
    GitDiffIngester,
    LogIngester,
    RegexSecretRedactor,
    ScriptIngester,
    TerminalIngester,
)


# ──────────────────────────────────────────────────────────────────────────────
# Test doubles
# ──────────────────────────────────────────────────────────────────────────────

class InMemoryActivityStore(IActivityStore):
    """Minimal in-memory store for unit tests."""

    def __init__(self) -> None:
        self._activities: dict[str, RawActivity] = {}

    def save(self, activity: RawActivity) -> None:
        self._activities[str(activity.id)] = activity

    def get(self, activity_id: str) -> RawActivity | None:
        return self._activities.get(activity_id)

    def list_by_type(
        self,
        activity_type: ActivityType,
        limit: int = 100,
        workspace: str | None = None,
    ) -> list[RawActivity]:
        results = [a for a in self._activities.values() if a.activity_type == activity_type]
        if workspace is not None:
            results = [a for a in results if a.workspace == workspace]
        return results[:limit]

    def count(self, workspace: str | None = None) -> int:
        if workspace is None:
            return len(self._activities)
        return sum(1 for a in self._activities.values() if a.workspace == workspace)

    @property
    def saved(self) -> list[RawActivity]:
        return list(self._activities.values())


class FailingStore(IActivityStore):
    """Store that always raises on save."""

    def save(self, activity: RawActivity) -> None:
        raise RuntimeError("disk full")

    def get(self, activity_id: str) -> RawActivity | None:
        return None

    def list_by_type(self, activity_type: ActivityType, limit: int = 100, workspace: str | None = None) -> list[RawActivity]:
        return []

    def count(self, workspace: str | None = None) -> int:
        return 0


# ──────────────────────────────────────────────────────────────────────────────
# Fixtures
# ──────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def store() -> InMemoryActivityStore:
    return InMemoryActivityStore()


@pytest.fixture
def no_redact_config() -> IngestionConfig:
    return IngestionConfig(redact_secrets=False)


@pytest.fixture
def redact_config() -> IngestionConfig:
    return IngestionConfig(redact_secrets=True)


@pytest.fixture
def redactor() -> RegexSecretRedactor:
    return RegexSecretRedactor()


@pytest.fixture
def terminal(store: InMemoryActivityStore, no_redact_config: IngestionConfig) -> TerminalIngester:
    return TerminalIngester(store, None, no_redact_config, workspace="test")


@pytest.fixture
def terminal_with_redaction(
    store: InMemoryActivityStore,
    redact_config: IngestionConfig,
    redactor: RegexSecretRedactor,
) -> TerminalIngester:
    return TerminalIngester(store, redactor, redact_config, workspace="test")


# ──────────────────────────────────────────────────────────────────────────────
# RegexSecretRedactor
# ──────────────────────────────────────────────────────────────────────────────

class TestRegexSecretRedactor:
    def test_clean_content_passes_through(self, redactor: RegexSecretRedactor) -> None:
        content = "git status && git commit -m 'fix typo'"
        result, was_redacted = redactor.redact(content)
        assert result == content
        assert was_redacted is False

    def test_redacts_aws_access_key_id(self, redactor: RegexSecretRedactor) -> None:
        content = "export AWS_ACCESS_KEY_ID=AKIAIOSFODNN7EXAMPLE"
        result, was_redacted = redactor.redact(content)
        assert "AKIAIOSFODNN7EXAMPLE" not in result
        assert "[REDACTED:aws_access_key_id]" in result
        assert was_redacted is True

    def test_redacts_github_token(self, redactor: RegexSecretRedactor) -> None:
        token = "ghp_" + "A" * 36
        content = f"git clone https://user:{token}@github.com/org/repo.git"
        result, was_redacted = redactor.redact(content)
        assert token not in result
        assert was_redacted is True

    def test_redacts_jwt_token(self, redactor: RegexSecretRedactor) -> None:
        jwt = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6IkpvaG4ifQ.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"
        content = f"Authorization: Bearer {jwt}"
        result, was_redacted = redactor.redact(content)
        assert jwt not in result
        assert was_redacted is True

    def test_redacts_password_in_url(self, redactor: RegexSecretRedactor) -> None:
        content = "psql postgresql://admin:s3cr3tPassw0rd@db.example.com:5432/mydb"
        result, was_redacted = redactor.redact(content)
        assert "s3cr3tPassw0rd" not in result
        assert was_redacted is True

    def test_redacts_env_password_assignment(self, redactor: RegexSecretRedactor) -> None:
        content = "DATABASE_PASSWORD=mysuperpassword123"
        result, was_redacted = redactor.redact(content)
        assert "mysuperpassword123" not in result
        assert was_redacted is True

    def test_redacts_bearer_token(self, redactor: RegexSecretRedactor) -> None:
        content = "curl -H 'Authorization: Bearer abcdef1234567890abcdef1234567890'"
        result, was_redacted = redactor.redact(content)
        assert "abcdef1234567890abcdef1234567890" not in result
        assert was_redacted is True

    def test_redacts_private_key_pem_block(self, redactor: RegexSecretRedactor) -> None:
        content = (
            "-----BEGIN RSA PRIVATE KEY-----\n"
            "MIIEowIBAAKCAQEA...\n"
            "-----END RSA PRIVATE KEY-----"
        )
        result, was_redacted = redactor.redact(content)
        assert "MIIEowIBAAKCAQEA" not in result
        assert was_redacted is True

    def test_redacts_slack_token(self, redactor: RegexSecretRedactor) -> None:
        part1 = "xo"
        part2 = "xb-12345678901-12345678901-abcdefghijklmnopqrstuvwx"
        content = f"SLACK_TOKEN={part1}{part2}"
        result, was_redacted = redactor.redact(content)
        assert "xox" + "b-" not in result
        assert was_redacted is True

    def test_detect_returns_type_names_without_modifying(self, redactor: RegexSecretRedactor) -> None:
        content = "export API_KEY=AKIAIOSFODNN7EXAMPLE something"
        detected = redactor.detect(content)
        # detect must not modify content
        result, _ = redactor.redact(content)
        assert "AKIAIOSFODNN7EXAMPLE" not in result
        assert isinstance(detected, list)
        assert len(detected) > 0
        assert any("aws" in d for d in detected)

    def test_detect_clean_content_returns_empty(self, redactor: RegexSecretRedactor) -> None:
        detected = redactor.detect("ls -la /home/user/projects")
        assert detected == []

    def test_custom_pattern_is_applied(self) -> None:
        r = RegexSecretRedactor(extra_patterns=[r"INTERNAL-[0-9A-F]{8}"])
        content = "trace_id=INTERNAL-DEADBEEF"
        result, was_redacted = r.redact(content)
        assert "INTERNAL-DEADBEEF" not in result
        assert was_redacted is True

    def test_invalid_custom_pattern_is_skipped(self) -> None:
        # Should not raise — bad pattern is logged and skipped
        r = RegexSecretRedactor(extra_patterns=["[invalid(regex"])
        result, _ = r.redact("clean content here")
        assert result == "clean content here"

    def test_multiple_secrets_all_redacted(self, redactor: RegexSecretRedactor) -> None:
        content = (
            "AWS_ACCESS_KEY_ID=AKIAIOSFODNN7EXAMPLE\n"
            "PASSWORD=supersecret99\n"
            "git clone https://user:pass@example.com/repo"
        )
        result, was_redacted = redactor.redact(content)
        assert "AKIAIOSFODNN7EXAMPLE" not in result
        assert "supersecret99" not in result
        assert was_redacted is True

    def test_empty_content_returns_unchanged(self, redactor: RegexSecretRedactor) -> None:
        result, was_redacted = redactor.redact("")
        assert result == ""
        assert was_redacted is False


# ──────────────────────────────────────────────────────────────────────────────
# BaseIngester (tested via TerminalIngester)
# ──────────────────────────────────────────────────────────────────────────────

class TestBaseIngesterPipeline:
    def test_successful_ingest_returns_success(
        self, terminal: TerminalIngester, store: InMemoryActivityStore
    ) -> None:
        result = terminal.ingest("bash", "ls -la")
        assert result.success is True
        assert result.activity_type == ActivityType.TERMINAL_COMMAND
        assert result.error is None
        assert isinstance(result.activity_id, UUID)

    def test_activity_is_persisted_to_store(
        self, terminal: TerminalIngester, store: InMemoryActivityStore
    ) -> None:
        result = terminal.ingest("bash", "docker ps")
        assert store.count() == 1
        saved = store.get(str(result.activity_id))
        assert saved is not None
        assert saved.content == "docker ps"

    def test_workspace_attached_to_activity(
        self, terminal: TerminalIngester, store: InMemoryActivityStore
    ) -> None:
        terminal.ingest("bash", "echo hello")
        saved = store.saved[0]
        assert saved.workspace == "test"

    def test_workspace_kwarg_overrides_default(
        self, store: InMemoryActivityStore, no_redact_config: IngestionConfig
    ) -> None:
        ingester = TerminalIngester(store, None, no_redact_config, workspace="default")
        ingester.ingest("bash", "pwd", workspace="payments")
        assert store.saved[0].workspace == "payments"

    def test_session_id_propagated(
        self, terminal: TerminalIngester, store: InMemoryActivityStore
    ) -> None:
        terminal.ingest("bash", "ps aux", session_id="sess-xyz")
        assert store.saved[0].session_id == "sess-xyz"

    def test_content_size_limit_raises(
        self, store: InMemoryActivityStore, no_redact_config: IngestionConfig
    ) -> None:
        # Minimum allowed by IngestionConfig is 1024 bytes
        limit_config = IngestionConfig(redact_secrets=False, max_content_bytes=1024)
        ingester = TerminalIngester(store, None, limit_config)
        with pytest.raises(ContentSizeError):
            ingester.ingest("bash", "A" * 1500)

    def test_empty_source_returns_failure(self, terminal: TerminalIngester) -> None:
        result = terminal.ingest("", "ls")
        assert result.success is False
        assert result.error is not None

    def test_whitespace_source_returns_failure(self, terminal: TerminalIngester) -> None:
        result = terminal.ingest("   ", "ls")
        assert result.success is False

    def test_redaction_applied_when_enabled(
        self,
        terminal_with_redaction: TerminalIngester,
        store: InMemoryActivityStore,
    ) -> None:
        secret_cmd = "curl -H 'Authorization: Bearer abcdefghij1234567890abcdefghij'"
        result = terminal_with_redaction.ingest("bash", secret_cmd)
        assert result.success is True
        assert result.redacted is True
        saved = store.saved[0]
        assert saved.redaction_status == RedactionStatus.REDACTED
        assert "abcdefghij1234567890abcdefghij" not in saved.content

    def test_clean_content_not_marked_redacted(
        self,
        terminal_with_redaction: TerminalIngester,
        store: InMemoryActivityStore,
    ) -> None:
        result = terminal_with_redaction.ingest("bash", "git status")
        assert result.success is True
        assert result.redacted is False
        assert store.saved[0].redaction_status == RedactionStatus.CLEAN

    def test_redaction_disabled_marks_clean(
        self, terminal: TerminalIngester, store: InMemoryActivityStore
    ) -> None:
        terminal.ingest("bash", "echo secret=abc12345678")
        assert store.saved[0].redaction_status == RedactionStatus.CLEAN

    def test_skip_pattern_blocks_ingestion(
        self, store: InMemoryActivityStore
    ) -> None:
        config = IngestionConfig(redact_secrets=False, skip_patterns=[r"DROP TABLE"])
        ingester = TerminalIngester(store, None, config)
        result = ingester.ingest("bash", "psql -c 'DROP TABLE users'")
        assert result.success is False
        assert store.count() == 0

    def test_explicit_timestamp_kwarg_is_used(
        self, terminal: TerminalIngester, store: InMemoryActivityStore
    ) -> None:
        fixed = datetime(2025, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
        terminal.ingest("bash", "date", timestamp=fixed)
        assert store.saved[0].timestamp == fixed

    def test_processing_ms_is_non_negative(self, terminal: TerminalIngester) -> None:
        result = terminal.ingest("bash", "echo hi")
        assert result.processing_ms >= 0

    def test_store_error_raises_ingestion_error(
        self, no_redact_config: IngestionConfig
    ) -> None:
        from ewis.core.errors import IngestionError
        ingester = TerminalIngester(FailingStore(), None, no_redact_config)
        with pytest.raises(IngestionError):
            ingester.ingest("bash", "ls")


# ──────────────────────────────────────────────────────────────────────────────
# TerminalIngester
# ──────────────────────────────────────────────────────────────────────────────

class TestTerminalIngester:
    def test_can_handle_bash(self, terminal: TerminalIngester) -> None:
        assert terminal.can_handle("bash") is True

    def test_can_handle_zsh(self, terminal: TerminalIngester) -> None:
        assert terminal.can_handle("zsh") is True

    def test_can_handle_history_suffix(self, terminal: TerminalIngester) -> None:
        assert terminal.can_handle(".bash_history") is True
        assert terminal.can_handle("zsh_history") is True

    def test_cannot_handle_python_script(self, terminal: TerminalIngester) -> None:
        assert terminal.can_handle("script.py") is False

    def test_metadata_captures_exit_code(
        self, terminal: TerminalIngester, store: InMemoryActivityStore
    ) -> None:
        terminal.ingest("bash", "false", exit_code=1)
        assert store.saved[0].metadata["exit_code"] == 1

    def test_metadata_captures_cwd(
        self, terminal: TerminalIngester, store: InMemoryActivityStore
    ) -> None:
        terminal.ingest("bash", "ls", cwd="/home/user/project")
        assert store.saved[0].metadata["cwd"] == "/home/user/project"

    def test_metadata_extracts_command_name(
        self, terminal: TerminalIngester, store: InMemoryActivityStore
    ) -> None:
        terminal.ingest("bash", "kubectl get pods -n production")
        meta = store.saved[0].metadata
        assert meta["command_name"] == "kubectl"
        assert meta["arg_count"] == 4

    def test_metadata_handles_quoted_args(
        self, terminal: TerminalIngester, store: InMemoryActivityStore
    ) -> None:
        terminal.ingest("bash", "git commit -m 'fix the bug'")
        meta = store.saved[0].metadata
        assert meta["command_name"] == "git"

    def test_zsh_extended_history_timestamp(
        self, terminal: TerminalIngester, store: InMemoryActivityStore
    ) -> None:
        # ": 1716854400:0;ls -la" — unix timestamp 2024-05-28 00:00:00 UTC
        terminal.ingest("bash", ": 1716854400:0;ls -la")
        ts = store.saved[0].timestamp
        assert ts.year == 2024
        assert ts.tzinfo is not None

    def test_activity_type_is_terminal_command(self, terminal: TerminalIngester) -> None:
        assert terminal.activity_type == ActivityType.TERMINAL_COMMAND


# ──────────────────────────────────────────────────────────────────────────────
# LogIngester
# ──────────────────────────────────────────────────────────────────────────────

class TestLogIngester:
    @pytest.fixture
    def log_ingester(
        self, store: InMemoryActivityStore, no_redact_config: IngestionConfig
    ) -> LogIngester:
        return LogIngester(store, None, no_redact_config, workspace="test")

    def test_can_handle_dot_log(self, log_ingester: LogIngester) -> None:
        assert log_ingester.can_handle("app.log") is True

    def test_can_handle_syslog(self, log_ingester: LogIngester) -> None:
        assert log_ingester.can_handle("syslog") is True

    def test_can_handle_stdout(self, log_ingester: LogIngester) -> None:
        assert log_ingester.can_handle("stdout") is True

    def test_cannot_handle_git_source(self, log_ingester: LogIngester) -> None:
        assert log_ingester.can_handle("git") is False

    def test_activity_type_is_log_entry(self, log_ingester: LogIngester) -> None:
        assert log_ingester.activity_type == ActivityType.LOG_ENTRY

    def test_json_log_parsed_structured(
        self, log_ingester: LogIngester, store: InMemoryActivityStore
    ) -> None:
        json_log = '{"level": "ERROR", "logger": "app.db", "msg": "connection timeout", "timestamp": "2025-01-01T10:00:00Z"}'
        log_ingester.ingest("app.log", json_log)
        meta = store.saved[0].metadata
        assert meta["structured"] is True
        assert meta["log_level"] == "ERROR"
        assert meta["logger_name"] == "app.db"
        assert meta["message"] == "connection timeout"

    def test_json_log_timestamp_extracted(
        self, log_ingester: LogIngester, store: InMemoryActivityStore
    ) -> None:
        json_log = '{"level": "INFO", "msg": "started", "timestamp": "2025-06-01T08:00:00Z"}'
        log_ingester.ingest("app.log", json_log)
        ts = store.saved[0].timestamp
        assert ts.year == 2025
        assert ts.month == 6

    def test_plain_text_log_parsed(
        self, log_ingester: LogIngester, store: InMemoryActivityStore
    ) -> None:
        plain = "2025-01-01 10:00:00 ERROR Failed to connect to database"
        log_ingester.ingest("app.log", plain)
        meta = store.saved[0].metadata
        assert meta["structured"] is False
        assert meta["log_level"] == "ERROR"

    def test_warn_normalised_to_warning(
        self, log_ingester: LogIngester, store: InMemoryActivityStore
    ) -> None:
        log_ingester.ingest("app.log", "2025-01-01 WARN slow query detected")
        assert store.saved[0].metadata["log_level"] == "WARNING"

    def test_plain_text_timestamp_extracted(
        self, log_ingester: LogIngester, store: InMemoryActivityStore
    ) -> None:
        plain = "2025-03-15T14:30:00Z INFO Service started"
        log_ingester.ingest("app.log", plain)
        ts = store.saved[0].timestamp
        assert ts.month == 3
        assert ts.day == 15

    def test_severity_field_accepted(
        self, log_ingester: LogIngester, store: InMemoryActivityStore
    ) -> None:
        json_log = '{"severity": "CRITICAL", "msg": "out of memory"}'
        log_ingester.ingest("app.log", json_log)
        assert store.saved[0].metadata["log_level"] == "CRITICAL"


# ──────────────────────────────────────────────────────────────────────────────
# ScriptIngester
# ──────────────────────────────────────────────────────────────────────────────

class TestScriptIngester:
    @pytest.fixture
    def script_ingester(
        self, store: InMemoryActivityStore, no_redact_config: IngestionConfig
    ) -> ScriptIngester:
        return ScriptIngester(store, None, no_redact_config, workspace="test")

    def test_can_handle_sh_extension(self, script_ingester: ScriptIngester) -> None:
        assert script_ingester.can_handle("deploy.sh") is True

    def test_can_handle_py_extension(self, script_ingester: ScriptIngester) -> None:
        assert script_ingester.can_handle("build.py") is True

    def test_can_handle_bash_extension(self, script_ingester: ScriptIngester) -> None:
        assert script_ingester.can_handle("setup.bash") is True

    def test_cannot_handle_log_file(self, script_ingester: ScriptIngester) -> None:
        assert script_ingester.can_handle("app.log") is False

    def test_activity_type_is_script_execution(self, script_ingester: ScriptIngester) -> None:
        assert script_ingester.activity_type == ActivityType.SCRIPT_EXECUTION

    def test_python_language_detected_by_extension(
        self, script_ingester: ScriptIngester, store: InMemoryActivityStore
    ) -> None:
        script_ingester.ingest("deploy.py", "import os\nprint('hello')")
        assert store.saved[0].metadata["language"] == "python"

    def test_bash_language_detected_by_extension(
        self, script_ingester: ScriptIngester, store: InMemoryActivityStore
    ) -> None:
        script_ingester.ingest("setup.sh", "#!/bin/bash\necho hello")
        assert store.saved[0].metadata["language"] == "bash"

    def test_python_detected_by_shebang(
        self, script_ingester: ScriptIngester, store: InMemoryActivityStore
    ) -> None:
        script_ingester.ingest("script", "#!/usr/bin/env python3\nprint('hi')")
        assert store.saved[0].metadata["language"] == "python"

    def test_shebang_extracted(
        self, script_ingester: ScriptIngester, store: InMemoryActivityStore
    ) -> None:
        script_ingester.ingest("run.sh", "#!/bin/bash\necho hi")
        assert store.saved[0].metadata["shebang"] == "/bin/bash"

    def test_line_count_correct(
        self, script_ingester: ScriptIngester, store: InMemoryActivityStore
    ) -> None:
        content = "line1\nline2\nline3\n"
        script_ingester.ingest("run.sh", content)
        # splitlines() strips the trailing newline — 3 real lines
        assert store.saved[0].metadata["line_count"] == 3

    def test_python_function_count(
        self, script_ingester: ScriptIngester, store: InMemoryActivityStore
    ) -> None:
        content = "def foo():\n    pass\n\ndef bar():\n    pass\n"
        script_ingester.ingest("module.py", content)
        assert store.saved[0].metadata["function_count"] == 2

    def test_exit_code_in_metadata(
        self, script_ingester: ScriptIngester, store: InMemoryActivityStore
    ) -> None:
        script_ingester.ingest("run.sh", "exit 0", exit_code=0)
        assert store.saved[0].metadata["exit_code"] == 0


# ──────────────────────────────────────────────────────────────────────────────
# AIChatIngester
# ──────────────────────────────────────────────────────────────────────────────

class TestAIChatIngester:
    @pytest.fixture
    def chat_ingester(
        self, store: InMemoryActivityStore, no_redact_config: IngestionConfig
    ) -> AIChatIngester:
        return AIChatIngester(store, None, no_redact_config, workspace="test")

    def test_can_handle_claude(self, chat_ingester: AIChatIngester) -> None:
        assert chat_ingester.can_handle("claude") is True

    def test_can_handle_chatgpt(self, chat_ingester: AIChatIngester) -> None:
        assert chat_ingester.can_handle("chatgpt") is True

    def test_can_handle_source_with_chat(self, chat_ingester: AIChatIngester) -> None:
        assert chat_ingester.can_handle("my_chat_log") is True

    def test_cannot_handle_bash(self, chat_ingester: AIChatIngester) -> None:
        assert chat_ingester.can_handle("bash") is False

    def test_activity_type_is_ai_chat(self, chat_ingester: AIChatIngester) -> None:
        assert chat_ingester.activity_type == ActivityType.AI_CHAT

    def test_structured_json_parsed(
        self, chat_ingester: AIChatIngester, store: InMemoryActivityStore
    ) -> None:
        payload = '{"role": "user", "model": "claude-3-opus", "content": "hello"}'
        chat_ingester.ingest("claude", payload)
        meta = store.saved[0].metadata
        assert meta["structured"] is True
        assert meta["role"] == "user"
        assert meta["model"] == "claude-3-opus"

    def test_openai_messages_array_parsed(
        self, chat_ingester: AIChatIngester, store: InMemoryActivityStore
    ) -> None:
        payload = (
            '{"model": "gpt-4", "messages": ['
            '{"role": "user", "content": "hi"},'
            '{"role": "assistant", "content": "hello"}'
            ']}'
        )
        chat_ingester.ingest("chatgpt", payload)
        meta = store.saved[0].metadata
        assert meta["turn_count"] == 2

    def test_plain_text_role_detected(
        self, chat_ingester: AIChatIngester, store: InMemoryActivityStore
    ) -> None:
        content = "User: How do I deploy this?\nAssistant: Use kubectl apply."
        chat_ingester.ingest("claude", content)
        meta = store.saved[0].metadata
        assert meta["structured"] is False
        assert meta["turn_count"] == 2

    def test_role_kwarg_used(
        self, chat_ingester: AIChatIngester, store: InMemoryActivityStore
    ) -> None:
        chat_ingester.ingest("claude", "some response text", role="assistant")
        assert store.saved[0].metadata["role"] == "assistant"

    def test_human_role_normalised_to_user(
        self, chat_ingester: AIChatIngester, store: InMemoryActivityStore
    ) -> None:
        payload = '{"role": "human", "content": "hello"}'
        chat_ingester.ingest("claude", payload)
        assert store.saved[0].metadata["role"] == "user"

    def test_model_kwarg_captured(
        self, chat_ingester: AIChatIngester, store: InMemoryActivityStore
    ) -> None:
        chat_ingester.ingest("claude", "some text", model="claude-3-5-sonnet")
        assert store.saved[0].metadata["model"] == "claude-3-5-sonnet"


# ──────────────────────────────────────────────────────────────────────────────
# GitCommitIngester
# ──────────────────────────────────────────────────────────────────────────────

class TestGitCommitIngester:
    @pytest.fixture
    def commit_ingester(
        self, store: InMemoryActivityStore, no_redact_config: IngestionConfig
    ) -> GitCommitIngester:
        return GitCommitIngester(store, None, no_redact_config, workspace="test")

    _SAMPLE_COMMIT = (
        "commit 1234567890abcdef1234567890abcdef12345678\n"
        "Author: Jane Doe <jane@example.com>\n"
        "Date:   Mon Jan 01 10:00:00 2024 +0000\n\n"
        "    Add retry logic to deployment pipeline\n"
    )

    def test_can_handle_git(self, commit_ingester: GitCommitIngester) -> None:
        assert commit_ingester.can_handle("git") is True

    def test_can_handle_git_log(self, commit_ingester: GitCommitIngester) -> None:
        assert commit_ingester.can_handle("git_log") is True

    def test_can_handle_dot_git_path(self, commit_ingester: GitCommitIngester) -> None:
        assert commit_ingester.can_handle("myrepo.git") is True

    def test_cannot_handle_git_diff(self, commit_ingester: GitCommitIngester) -> None:
        assert commit_ingester.can_handle("git_diff") is False

    def test_activity_type_is_git_commit(self, commit_ingester: GitCommitIngester) -> None:
        assert commit_ingester.activity_type == ActivityType.GIT_COMMIT

    def test_commit_hash_extracted(
        self, commit_ingester: GitCommitIngester, store: InMemoryActivityStore
    ) -> None:
        commit_ingester.ingest("git", self._SAMPLE_COMMIT)
        meta = store.saved[0].metadata
        assert meta["commit_hash"] == "1234567890abcdef1234567890abcdef12345678"
        assert meta["short_hash"] == "12345678"

    def test_author_extracted(
        self, commit_ingester: GitCommitIngester, store: InMemoryActivityStore
    ) -> None:
        commit_ingester.ingest("git", self._SAMPLE_COMMIT)
        meta = store.saved[0].metadata
        assert meta["author_name"] == "Jane Doe"
        assert meta["author_email"] == "jane@example.com"

    def test_subject_extracted(
        self, commit_ingester: GitCommitIngester, store: InMemoryActivityStore
    ) -> None:
        commit_ingester.ingest("git", self._SAMPLE_COMMIT)
        assert "retry logic" in store.saved[0].metadata["subject"]

    def test_git_date_parsed(
        self, commit_ingester: GitCommitIngester, store: InMemoryActivityStore
    ) -> None:
        commit_ingester.ingest("git", self._SAMPLE_COMMIT)
        ts = store.saved[0].timestamp
        assert ts.year == 2024
        assert ts.month == 1

    def test_oneline_format_parsed(
        self, commit_ingester: GitCommitIngester, store: InMemoryActivityStore
    ) -> None:
        commit_ingester.ingest("git_log", "abc1234 Fix null pointer in auth module")
        meta = store.saved[0].metadata
        assert meta["short_hash"] == "abc1234"
        assert "null pointer" in meta["subject"]

    def test_branch_kwarg_captured(
        self, commit_ingester: GitCommitIngester, store: InMemoryActivityStore
    ) -> None:
        commit_ingester.ingest("git", self._SAMPLE_COMMIT, branch="main")
        assert store.saved[0].metadata["branch"] == "main"


# ──────────────────────────────────────────────────────────────────────────────
# GitDiffIngester
# ──────────────────────────────────────────────────────────────────────────────

class TestGitDiffIngester:
    @pytest.fixture
    def diff_ingester(
        self, store: InMemoryActivityStore, no_redact_config: IngestionConfig
    ) -> GitDiffIngester:
        return GitDiffIngester(store, None, no_redact_config, workspace="test")

    _SAMPLE_DIFF = (
        "diff --git a/src/auth.py b/src/auth.py\n"
        "index 1234567..abcdef0 100644\n"
        "--- a/src/auth.py\n"
        "+++ b/src/auth.py\n"
        "@@ -10,6 +10,10 @@ def authenticate(user):\n"
        "-    return None\n"
        "+    if not user.is_active:\n"
        "+        raise AuthError('inactive user')\n"
        "+    return user.token\n"
        "diff --git a/tests/test_auth.py b/tests/test_auth.py\n"
        "index 0000000..1111111 100644\n"
        "--- /dev/null\n"
        "+++ b/tests/test_auth.py\n"
        "@@ -0,0 +1,5 @@\n"
        "+import pytest\n"
        "+\n"
        "+def test_inactive_user():\n"
        "+    pass\n"
    )

    def test_can_handle_git_diff(self, diff_ingester: GitDiffIngester) -> None:
        assert diff_ingester.can_handle("git_diff") is True

    def test_cannot_handle_git_commit(self, diff_ingester: GitDiffIngester) -> None:
        assert diff_ingester.can_handle("git_commit") is False

    def test_activity_type_is_git_diff(self, diff_ingester: GitDiffIngester) -> None:
        assert diff_ingester.activity_type == ActivityType.GIT_DIFF

    def test_files_changed_counted(
        self, diff_ingester: GitDiffIngester, store: InMemoryActivityStore
    ) -> None:
        diff_ingester.ingest("git_diff", self._SAMPLE_DIFF)
        assert store.saved[0].metadata["files_changed"] == 2

    def test_changed_files_listed(
        self, diff_ingester: GitDiffIngester, store: InMemoryActivityStore
    ) -> None:
        diff_ingester.ingest("git_diff", self._SAMPLE_DIFF)
        changed = store.saved[0].metadata["changed_files"]
        assert "src/auth.py" in changed
        assert "tests/test_auth.py" in changed

    def test_hunk_count(
        self, diff_ingester: GitDiffIngester, store: InMemoryActivityStore
    ) -> None:
        diff_ingester.ingest("git_diff", self._SAMPLE_DIFF)
        assert store.saved[0].metadata["hunk_count"] == 2

    def test_additions_counted(
        self, diff_ingester: GitDiffIngester, store: InMemoryActivityStore
    ) -> None:
        diff_ingester.ingest("git_diff", self._SAMPLE_DIFF)
        assert store.saved[0].metadata["additions"] >= 3

    def test_deletions_counted(
        self, diff_ingester: GitDiffIngester, store: InMemoryActivityStore
    ) -> None:
        diff_ingester.ingest("git_diff", self._SAMPLE_DIFF)
        assert store.saved[0].metadata["deletions"] >= 1

    def test_commit_hash_kwarg_captured(
        self, diff_ingester: GitDiffIngester, store: InMemoryActivityStore
    ) -> None:
        diff_ingester.ingest("git_diff", self._SAMPLE_DIFF, commit_hash="abc123")
        assert store.saved[0].metadata["commit_hash"] == "abc123"

    def test_empty_diff_no_files(
        self, diff_ingester: GitDiffIngester, store: InMemoryActivityStore
    ) -> None:
        diff_ingester.ingest("git_diff", "")
        meta = store.saved[0].metadata
        assert meta["files_changed"] == 0
        assert meta["additions"] == 0
        assert meta["deletions"] == 0
