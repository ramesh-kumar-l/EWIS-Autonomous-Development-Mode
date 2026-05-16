"""Script ingester.

Ingests shell scripts, Python scripts, and other executable files as
SCRIPT_EXECUTION activities. Detects language from file extension or shebang,
extracts structural metadata (line count, function definitions, shebang).

Accepted sources: files ending in .sh, .bash, .zsh, .py, .fish, .ps1, or
the literal strings "script" / "script_execution".
"""

from __future__ import annotations

import re
from typing import Any

from ewis.core.logging import get_logger
from ewis.core.types import ActivityType
from ewis.ingestion.base import BaseIngester

_log = get_logger(__name__)

_SCRIPT_EXTENSIONS: frozenset[str] = frozenset({
    ".sh", ".bash", ".zsh", ".ksh", ".fish", ".py", ".ps1", ".rb", ".pl",
})
_SCRIPT_SOURCES: frozenset[str] = frozenset({"script", "script_execution"})

# Shebang on the very first line
_SHEBANG_RE = re.compile(r"^#!(.*)")
# Python function definitions
_PY_FUNC_RE = re.compile(r"^(?:async\s+)?def\s+\w+", re.MULTILINE)
# Bash function definitions: name() { or function name {
_SH_FUNC_RE = re.compile(r"^\w+\s*\(\s*\)\s*\{|^function\s+\w+\s*\{", re.MULTILINE)


class ScriptIngester(BaseIngester):
    """Ingest bash, Python, or other script files as engineering activities."""

    @property
    def activity_type(self) -> ActivityType:
        return ActivityType.SCRIPT_EXECUTION

    def can_handle(self, source: str) -> bool:
        lower = source.lower()
        return any(lower.endswith(ext) for ext in _SCRIPT_EXTENSIONS) or lower in _SCRIPT_SOURCES

    # ------------------------------------------------------------------
    # BaseIngester hooks
    # ------------------------------------------------------------------

    def _parse_metadata(self, source: str, content: str, **kwargs: Any) -> dict[str, Any]:
        meta: dict[str, Any] = {"script_path": source}

        language = _detect_language(source, content)
        meta["language"] = language

        # Shebang
        first_line = content.lstrip().split("\n")[0] if content.strip() else ""
        m = _SHEBANG_RE.match(first_line)
        if m:
            meta["shebang"] = m.group(1).strip()

        # Line statistics
        lines = content.splitlines()
        meta["line_count"] = len(lines)
        meta["non_empty_lines"] = sum(1 for ln in lines if ln.strip())
        meta["comment_lines"] = sum(
            1 for ln in lines if ln.strip().startswith(("#", "//", "--", "REM", "rem"))
        )

        # Function count per language
        if language == "python":
            meta["function_count"] = len(_PY_FUNC_RE.findall(content))
        elif language in ("bash", "shell", "zsh", "fish", "powershell"):
            meta["function_count"] = len(_SH_FUNC_RE.findall(content))
        else:
            meta["function_count"] = 0

        # Runtime context from caller
        if (exit_code := kwargs.get("exit_code")) is not None:
            meta["exit_code"] = int(exit_code)
        if duration_ms := kwargs.get("duration_ms"):
            meta["duration_ms"] = int(duration_ms)

        return meta


# ------------------------------------------------------------------
# Module helpers
# ------------------------------------------------------------------

def _detect_language(source: str, content: str) -> str:
    """Infer the scripting language from extension then shebang."""
    lower = source.lower()
    if lower.endswith(".py"):
        return "python"
    if lower.endswith((".sh", ".bash")):
        return "bash"
    if lower.endswith(".zsh"):
        return "zsh"
    if lower.endswith(".fish"):
        return "fish"
    if lower.endswith(".ps1"):
        return "powershell"
    if lower.endswith((".rb",)):
        return "ruby"
    if lower.endswith(".pl"):
        return "perl"

    # Fall back to shebang
    first_line = content.lstrip().split("\n")[0] if content.strip() else ""
    m = _SHEBANG_RE.match(first_line)
    if m:
        interp = m.group(1).strip().lower()
        if "python" in interp:
            return "python"
        if "bash" in interp:
            return "bash"
        if "zsh" in interp:
            return "zsh"
        if "fish" in interp:
            return "fish"
        if "sh" in interp:
            return "shell"
        if "ruby" in interp or "ruby" in interp:
            return "ruby"
        if "perl" in interp:
            return "perl"
        if "node" in interp or "nodejs" in interp:
            return "javascript"
    return "unknown"
