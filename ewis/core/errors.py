"""EWIS exception hierarchy.

All exceptions carry a `code` string for structured error handling and
logging. Use the most specific subclass available.
"""

from __future__ import annotations


class EWISError(Exception):
    """Base exception for all EWIS errors."""

    def __init__(self, message: str, code: str | None = None) -> None:
        super().__init__(message)
        self.code = code or self.__class__.__name__
        self.message = message

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(code={self.code!r}, message={self.message!r})"


class IngestionError(EWISError):
    """Raised when activity ingestion fails."""


class ExtractionError(EWISError):
    """Raised when workflow extraction fails."""


class StorageError(EWISError):
    """Raised when a storage read or write fails."""


class RetrievalError(EWISError):
    """Raised when a retrieval or search operation fails."""


class IndexingError(RetrievalError):
    """Raised when vector indexing fails."""


class ConfigurationError(EWISError):
    """Raised when configuration is invalid or missing."""


class SecurityError(EWISError):
    """Raised when a security constraint is violated."""


class RedactionError(SecurityError):
    """Raised when secret redaction cannot complete safely."""


class WorkspaceError(EWISError):
    """Raised when a workspace isolation constraint is violated."""


class SchemaError(EWISError):
    """Raised when data does not conform to an expected schema."""


class ContentSizeError(IngestionError):
    """Raised when ingested content exceeds the configured size limit."""


class PathSafetyError(SecurityError):
    """Raised when a file path fails safety validation."""


class PluginError(EWISError):
    """Raised when a plugin fails to load or execute."""
