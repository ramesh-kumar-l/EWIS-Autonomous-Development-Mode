"""Filesystem-backed store for playbooks and JSON exports.

Enforces strict name sanitization to prevent path traversal. All file
operations use UTF-8 encoding. The store manages a single flat directory —
subdirectory structure is not supported (use multiple stores).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ewis.core.errors import PathSafetyError, StorageError
from ewis.core.logging import get_logger

log = get_logger(__name__)

_SAFE_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_.")


class FileSystemStore:
    """Manages file-based storage for playbooks and exports.

    All file names are sanitized: only alphanumeric characters, hyphens,
    underscores, and dots are allowed. Path traversal sequences are rejected.
    """

    def __init__(self, base_dir: Path) -> None:
        self._base_dir = base_dir
        base_dir.mkdir(parents=True, exist_ok=True)
        log.info("FileSystemStore ready", base_dir=str(base_dir))

    @property
    def base_dir(self) -> Path:
        return self._base_dir

    def write(self, name: str, content: str, extension: str = "md") -> Path:
        """Write text content to a named file. Returns the written path."""
        file_path = self._resolve(name, extension)
        try:
            file_path.write_text(content, encoding="utf-8")
            log.info("File written", path=str(file_path), bytes=len(content.encode("utf-8")))
            return file_path
        except OSError as exc:
            raise StorageError(f"Failed to write {file_path.name}") from exc

    def read(self, name: str, extension: str = "md") -> str | None:
        """Read text content from a named file. Returns None if not found."""
        file_path = self._resolve(name, extension)
        if not file_path.exists():
            return None
        try:
            return file_path.read_text(encoding="utf-8")
        except OSError as exc:
            raise StorageError(f"Failed to read {file_path.name}") from exc

    def delete(self, name: str, extension: str = "md") -> bool:
        """Delete a named file. Returns True if deleted, False if not found."""
        file_path = self._resolve(name, extension)
        if not file_path.exists():
            return False
        file_path.unlink()
        log.info("File deleted", path=str(file_path))
        return True

    def list_files(self, extension: str = "md") -> list[Path]:
        """Return all files with the given extension, sorted by name."""
        return sorted(self._base_dir.glob(f"*.{extension}"))

    def exists(self, name: str, extension: str = "md") -> bool:
        """Return True if the named file exists."""
        return self._resolve(name, extension).exists()

    def write_json(self, name: str, data: Any) -> Path:
        """Serialize data as JSON and write to a named .json file."""
        content = json.dumps(data, indent=2, default=str, ensure_ascii=False)
        return self.write(name, content, extension="json")

    def read_json(self, name: str) -> Any | None:
        """Read and deserialize a named .json file. Returns None if not found."""
        content = self.read(name, extension="json")
        if content is None:
            return None
        try:
            return json.loads(content)
        except json.JSONDecodeError as exc:
            raise StorageError(f"Invalid JSON in {name}.json") from exc

    def _resolve(self, name: str, extension: str) -> Path:
        safe_name = _sanitize(name)
        safe_ext = _sanitize(extension)
        return self._base_dir / f"{safe_name}.{safe_ext}"


def _sanitize(name: str) -> str:
    """Return a sanitized file name component or raise PathSafetyError."""
    if not name:
        raise PathSafetyError("File name must not be empty")
    if ".." in name:
        raise PathSafetyError(f"Path traversal detected in name: {name!r}")
    safe = "".join(c if c in _SAFE_CHARS else "_" for c in name)
    if not safe or safe.startswith("."):
        raise PathSafetyError(f"Name sanitized to unsafe value: {name!r} → {safe!r}")
    return safe
