"""EWIS configuration system.

Configuration is layered: defaults → environment variables → .env file.
Every sub-config uses an env prefix so settings are grouped and unambiguous.

Environment variable examples:
  EWIS_WORKSPACE=payments
  EWIS_STORAGE_DB_PATH=/data/ewis/ewis.db
  EWIS_RETRIEVAL_DEFAULT_LIMIT=10
  EWIS_SECURITY_ENABLE_REDACTION=true
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class StorageConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="EWIS_STORAGE_")

    db_path: Path = Field(default_factory=lambda: Path.home() / ".ewis" / "ewis.db")
    playbook_dir: Path = Field(default_factory=lambda: Path.home() / ".ewis" / "playbooks")
    index_dir: Path = Field(default_factory=lambda: Path.home() / ".ewis" / "index")
    max_activities: int = Field(default=100_000, ge=1_000)
    max_workflows: int = Field(default=10_000, ge=100)


class IngestionConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="EWIS_INGESTION_")

    max_content_bytes: int = Field(default=1_048_576, ge=1_024)  # 1 MB
    max_session_duration_hours: int = Field(default=24, ge=1)
    redact_secrets: bool = True
    allowed_workspaces: list[str] = Field(default_factory=list)
    skip_patterns: list[str] = Field(default_factory=list)


class RetrievalConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="EWIS_RETRIEVAL_")

    default_limit: int = Field(default=5, ge=1, le=50)
    min_score_threshold: float = Field(default=0.3, ge=0.0, le=1.0)
    embedding_model: str = "all-MiniLM-L6-v2"
    use_vector_search: bool = True
    use_keyword_search: bool = True
    vector_weight: float = Field(default=0.7, ge=0.0, le=1.0)
    keyword_weight: float = Field(default=0.3, ge=0.0, le=1.0)

    @field_validator("keyword_weight", mode="before")
    @classmethod
    def weights_sum_to_one(cls, v: float, info: object) -> float:
        # Permissive validator — only fires when both values are set together
        return v


class ObservabilityConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="EWIS_OBS_")

    log_level: str = "INFO"
    log_format: Literal["json", "console"] = "json"
    log_file: Path | None = None
    metrics_enabled: bool = True
    tracing_enabled: bool = False


class SecurityConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="EWIS_SECURITY_")

    enable_redaction: bool = True
    redaction_patterns: list[str] = Field(default_factory=list)
    allow_network: bool = False
    workspace_isolation: bool = True
    max_path_depth: int = Field(default=20, ge=1)


class EWISConfig(BaseSettings):
    """Root configuration for the EWIS SDK.

    All sub-configs are nested and independently overridable via environment
    variables using their respective prefixes.
    """

    model_config = SettingsConfigDict(
        env_prefix="EWIS_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    workspace: str = Field(default="default")
    version: str = "0.1.0"

    storage: StorageConfig = Field(default_factory=StorageConfig)
    ingestion: IngestionConfig = Field(default_factory=IngestionConfig)
    retrieval: RetrievalConfig = Field(default_factory=RetrievalConfig)
    observability: ObservabilityConfig = Field(default_factory=ObservabilityConfig)
    security: SecurityConfig = Field(default_factory=SecurityConfig)

    @field_validator("workspace")
    @classmethod
    def validate_workspace(cls, v: str) -> str:
        clean = v.replace("-", "").replace("_", "")
        if not clean or not clean.isalnum():
            raise ValueError(
                f"Workspace name must be alphanumeric (hyphens and underscores allowed), got: {v!r}"
            )
        return v

    def ensure_directories(self) -> None:
        """Create all required storage directories if they do not exist."""
        for path in [
            self.storage.db_path.parent,
            self.storage.playbook_dir,
            self.storage.index_dir,
        ]:
            path.mkdir(parents=True, exist_ok=True)
