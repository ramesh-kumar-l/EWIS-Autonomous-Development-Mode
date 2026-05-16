"""Terminal command ingester.

Handles single shell commands and shell history entries (bash, zsh, fish).
Supports zsh extended history format (timestamps encoded in the history line).

Accepted sources: "bash", "zsh", "fish", "sh", "*_history", "terminal", etc.
"""

from __future__ import annotations

import re
import shlex
from datetime import datetime, timezone
from typing import Any

from ewis.core.logging import get_logger
from ewis.core.types import ActivityType
from ewis.ingestion.base import BaseIngester

_log = get_logger(__name__)

_SHELL_NAMES = frozenset({"bash", "zsh", "fish", "sh", "dash", "ksh", "tcsh", "terminal", "console", "command_line"})

# zsh extended history: ": <unix_ts>:<elapsed>;<command>"
_ZSH_EXTENDED = re.compile(r"^:\s*(\d{10,})\s*:\s*\d+\s*;(.*)$", re.DOTALL)


class TerminalIngester(BaseIngester):
    """Ingest individual shell commands or zsh extended-history entries."""

    @property
    def activity_type(self) -> ActivityType:
        return ActivityType.TERMINAL_COMMAND

    def can_handle(self, source: str) -> bool:
        lower = source.lower()
        return (
            lower in _SHELL_NAMES
            or lower.endswith("_history")
            or lower.endswith(".history")
        )

    # ------------------------------------------------------------------
    # BaseIngester hooks
    # ------------------------------------------------------------------

    def _parse_metadata(self, source: str, content: str, **kwargs: Any) -> dict[str, Any]:
        meta: dict[str, Any] = {"shell": source.lower()}

        # Accept structured kwargs from callers
        if (exit_code := kwargs.get("exit_code")) is not None:
            meta["exit_code"] = int(exit_code)
        if cwd := kwargs.get("cwd"):
            meta["cwd"] = str(cwd)
        if duration_ms := kwargs.get("duration_ms"):
            meta["duration_ms"] = int(duration_ms)

        # Strip zsh extended-history prefix if present so we parse the actual command
        command_text = _strip_zsh_prefix(content)
        meta["command_name"], meta["arg_count"] = _parse_command(command_text)
        return meta

    def _extract_timestamp(self, content: str, **kwargs: Any) -> datetime | None:
        if ts := super()._extract_timestamp(content, **kwargs):
            return ts
        # zsh extended history encodes unix timestamp
        m = _ZSH_EXTENDED.match(content.strip())
        if m:
            try:
                return datetime.fromtimestamp(int(m.group(1)), tz=timezone.utc)
            except (ValueError, OSError) as exc:
                _log.debug("zsh_timestamp_parse_failed", error=str(exc))
        return None


# ------------------------------------------------------------------
# Module helpers
# ------------------------------------------------------------------

def _strip_zsh_prefix(content: str) -> str:
    """Remove ': <ts>:<elapsed>;' prefix from zsh extended history."""
    m = _ZSH_EXTENDED.match(content.strip())
    return m.group(2).strip() if m else content.strip()


def _parse_command(text: str) -> tuple[str, int]:
    """Return (command_name, arg_count) with best-effort shlex parsing."""
    if not text:
        return "", 0
    try:
        parts = shlex.split(text, posix=True)
        if parts:
            return parts[0], len(parts) - 1
    except ValueError:
        # Shlex fails on unclosed quotes — fall back to simple split
        pass
    tokens = text.split()
    return (tokens[0] if tokens else ""), max(0, len(tokens) - 1)
