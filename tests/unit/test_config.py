"""Unit tests for ewis.config.settings."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from ewis.config.settings import (
    EWISConfig,
    IngestionConfig,
    ObservabilityConfig,
    RetrievalConfig,
    SecurityConfig,
    StorageConfig,
)


class TestEWISConfig:
    def test_default_workspace(self) -> None:
        config = EWISConfig()
        assert config.workspace == "default"

    def test_custom_workspace(self) -> None:
        config = EWISConfig(workspace="payments-api")
        assert config.workspace == "payments-api"

    def test_workspace_with_underscores(self) -> None:
        config = EWISConfig(workspace="my_project")
        assert config.workspace == "my_project"

    def test_invalid_workspace_with_spaces(self) -> None:
        with pytest.raises(ValidationError, match="Workspace name"):
            EWISConfig(workspace="invalid workspace")

    def test_invalid_workspace_with_special_chars(self) -> None:
        with pytest.raises(ValidationError):
            EWISConfig(workspace="bad!name")

    def test_version_present(self) -> None:
        config = EWISConfig()
        assert config.version == "0.1.0"

    def test_sub_configs_present(self) -> None:
        config = EWISConfig()
        assert isinstance(config.storage, StorageConfig)
        assert isinstance(config.ingestion, IngestionConfig)
        assert isinstance(config.retrieval, RetrievalConfig)
        assert isinstance(config.observability, ObservabilityConfig)
        assert isinstance(config.security, SecurityConfig)

    def test_ensure_directories_creates_paths(self, tmp_path) -> None:
        config = EWISConfig(
            storage=StorageConfig(
                db_path=tmp_path / "sub" / "ewis.db",
                playbook_dir=tmp_path / "playbooks",
                index_dir=tmp_path / "index",
            )
        )
        config.ensure_directories()
        assert (tmp_path / "sub").exists()
        assert (tmp_path / "playbooks").exists()
        assert (tmp_path / "index").exists()


class TestStorageConfig:
    def test_max_activities_minimum(self) -> None:
        with pytest.raises(ValidationError):
            StorageConfig(max_activities=500)

    def test_max_workflows_minimum(self) -> None:
        with pytest.raises(ValidationError):
            StorageConfig(max_workflows=10)


class TestRetrievalConfig:
    def test_default_limit(self) -> None:
        config = RetrievalConfig()
        assert config.default_limit == 5

    def test_vector_and_keyword_defaults(self) -> None:
        config = RetrievalConfig()
        assert config.vector_weight == 0.7
        assert config.keyword_weight == 0.3

    def test_limit_bounds(self) -> None:
        with pytest.raises(ValidationError):
            RetrievalConfig(default_limit=0)
        with pytest.raises(ValidationError):
            RetrievalConfig(default_limit=51)

    def test_threshold_bounds(self) -> None:
        with pytest.raises(ValidationError):
            RetrievalConfig(min_score_threshold=-0.1)
        with pytest.raises(ValidationError):
            RetrievalConfig(min_score_threshold=1.1)


class TestSecurityConfig:
    def test_redaction_enabled_by_default(self) -> None:
        config = SecurityConfig()
        assert config.enable_redaction is True

    def test_network_disabled_by_default(self) -> None:
        config = SecurityConfig()
        assert config.allow_network is False

    def test_workspace_isolation_by_default(self) -> None:
        config = SecurityConfig()
        assert config.workspace_isolation is True
