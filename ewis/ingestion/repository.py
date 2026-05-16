"""Git repository activity ingesters.

Two concrete ingesters cover the two primary git data shapes:

- ``GitCommitIngester`` — ingests commit log entries (GIT_COMMIT).
  Parses commit hash, author, date, and short message from ``git log``
  output. Handles both full log format and ``--oneline`` format.

- ``GitDiffIngester`` — ingests diff output (GIT_DIFF).
  Counts changed files, hunks, additions, and deletions from
  ``git diff`` / ``git show`` output.

Accepted sources for commits: "git", "git_commit", "git_log", or any
path ending in ".git".
Accepted sources for diffs: "git_diff", or any source starting with
"git" and containing "diff".
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from ewis.core.logging import get_logger
from ewis.core.types import ActivityType
from ewis.ingestion.base import BaseIngester

_log = get_logger(__name__)

# ── Commit parsing ──────────────────────────────────────────────────
_COMMIT_HASH_RE = re.compile(r"^commit\s+([0-9a-f]{40})\s*$", re.IGNORECASE | re.MULTILINE)
_AUTHOR_RE = re.compile(r"^Author:\s+(.+?)\s+<([^>]+)>", re.MULTILINE)
_DATE_RE = re.compile(r"^Date:\s+(.+)$", re.MULTILINE)
_SUBJECT_RE = re.compile(r"^    (.+)$", re.MULTILINE)  # first indented line = subject
_ONELINE_RE = re.compile(r"^([0-9a-f]{7,40})\s+(.+)$")  # <hash> <subject>

# git log date format: "Thu Jan 16 10:30:00 2025 +0000"
_GIT_DATE_FMT = "%a %b %d %H:%M:%S %Y %z"

_COMMIT_SOURCES: frozenset[str] = frozenset({"git", "git_commit", "git_log"})
_DIFF_SOURCES: frozenset[str] = frozenset({"git_diff"})

# ── Diff parsing ────────────────────────────────────────────────────
_DIFF_FILE_RE = re.compile(r"^diff --git a/(.+?) b/(.+?)$", re.MULTILINE)
_HUNK_RE = re.compile(r"^@@\s", re.MULTILINE)


class GitCommitIngester(BaseIngester):
    """Ingest git commit log entries (``git log`` output)."""

    @property
    def activity_type(self) -> ActivityType:
        return ActivityType.GIT_COMMIT

    def can_handle(self, source: str) -> bool:
        lower = source.lower()
        return lower in _COMMIT_SOURCES or lower.endswith(".git")

    # ------------------------------------------------------------------
    # BaseIngester hooks
    # ------------------------------------------------------------------

    def _parse_metadata(self, source: str, content: str, **kwargs: Any) -> dict[str, Any]:
        meta: dict[str, Any] = {}

        if repo := kwargs.get("repository", source):
            meta["repository"] = str(repo)
        if branch := kwargs.get("branch"):
            meta["branch"] = str(branch)

        # Full git log format
        m = _COMMIT_HASH_RE.search(content)
        if m:
            meta["commit_hash"] = m.group(1)
            meta["short_hash"] = m.group(1)[:8]

        a = _AUTHOR_RE.search(content)
        if a:
            meta["author_name"] = a.group(1).strip()
            meta["author_email"] = a.group(2).strip()

        # Subject from first indented commit body line
        s = _SUBJECT_RE.search(content)
        if s:
            meta["subject"] = s.group(1).strip()[:200]

        # Oneline format fallback: "abc1234 Add feature X"
        if "commit_hash" not in meta:
            ol = _ONELINE_RE.match(content.strip())
            if ol:
                meta["commit_hash"] = ol.group(1)
                meta["short_hash"] = ol.group(1)[:8]
                meta["subject"] = ol.group(2).strip()[:200]

        return meta

    def _extract_timestamp(self, content: str, **kwargs: Any) -> datetime | None:
        if ts := super()._extract_timestamp(content, **kwargs):
            return ts
        m = _DATE_RE.search(content)
        if m:
            raw = m.group(1).strip()
            try:
                return datetime.strptime(raw, _GIT_DATE_FMT)
            except ValueError:
                _log.debug("git_date_parse_failed", raw=raw)
        return None


class GitDiffIngester(BaseIngester):
    """Ingest git diff output (``git diff`` / ``git show``)."""

    @property
    def activity_type(self) -> ActivityType:
        return ActivityType.GIT_DIFF

    def can_handle(self, source: str) -> bool:
        lower = source.lower()
        return lower in _DIFF_SOURCES or (lower.startswith("git") and "diff" in lower)

    # ------------------------------------------------------------------
    # BaseIngester hooks
    # ------------------------------------------------------------------

    def _parse_metadata(self, source: str, content: str, **kwargs: Any) -> dict[str, Any]:
        meta: dict[str, Any] = {}

        if repo := kwargs.get("repository", source):
            meta["repository"] = str(repo)
        if commit_hash := kwargs.get("commit_hash"):
            meta["commit_hash"] = str(commit_hash)
        if branch := kwargs.get("branch"):
            meta["branch"] = str(branch)

        # Changed files
        files = _DIFF_FILE_RE.findall(content)
        meta["files_changed"] = len(files)
        if files:
            meta["changed_files"] = [b for _, b in files]

        # Hunks
        meta["hunk_count"] = len(_HUNK_RE.findall(content))

        # Line additions / deletions (exclude diff file headers)
        lines = content.splitlines()
        meta["additions"] = sum(
            1 for ln in lines if ln.startswith("+") and not ln.startswith("+++")
        )
        meta["deletions"] = sum(
            1 for ln in lines if ln.startswith("-") and not ln.startswith("---")
        )

        return meta
