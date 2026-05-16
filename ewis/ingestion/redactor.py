"""Secret detection and content redaction for the EWIS ingestion pipeline.

Secrets are redacted before any content reaches the storage layer (ADR-007).
If redaction raises, the ingestion pipeline must reject the content — never
store raw content when redaction is mandatory.
"""

from __future__ import annotations

import re

from ewis.core.errors import RedactionError
from ewis.core.interfaces import ISecretRedactor
from ewis.core.logging import get_logger

_log = get_logger(__name__)

# Each entry is (secret_type_name, compiled_pattern).
# Patterns are ordered from most-specific to least-specific to reduce false positives.
_BUILTIN_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    # AWS access key IDs — extremely specific format
    (
        "aws_access_key_id",
        re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    ),
    # AWS secret access keys
    (
        "aws_secret_access_key",
        re.compile(
            r"(?i)aws[\w\s]*secret[\w\s]*(?:access[\w\s]*)?key\s*[=:]\s*[\"']?"
            r"[A-Za-z0-9/+]{40}[\"']?"
        ),
    ),
    # GitHub tokens (fine-grained and classic)
    (
        "github_token",
        re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36}\b"),
    ),
    # OpenAI API keys
    (
        "openai_api_key",
        re.compile(r"\bsk-[A-Za-z0-9]{20}T3BlbkFJ[A-Za-z0-9]{20}\b"),
    ),
    # Slack bot/user/workspace tokens
    (
        "slack_token",
        re.compile(r"\bxox[bpoa]-[0-9]{10,}-[0-9A-Za-z-]{20,}\b"),
    ),
    # Stripe live/test secret keys
    (
        "stripe_secret_key",
        re.compile(r"\bsk_(?:live|test)_[0-9A-Za-z]{24,}\b"),
    ),
    # JWT tokens (three base64url segments separated by dots)
    (
        "jwt_token",
        re.compile(
            r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"
        ),
    ),
    # Passwords embedded in URLs: any scheme://user:password@host
    (
        "password_in_url",
        re.compile(r"[a-zA-Z][a-zA-Z0-9+\-.]*://[^:@/\s]+:[^@/\s]{3,}@[^\s]+"),
    ),
    # PEM private key blocks
    (
        "private_key_pem",
        re.compile(
            r"-----BEGIN [A-Z ]+PRIVATE KEY-----[\s\S]+?-----END [A-Z ]+PRIVATE KEY-----",
            re.MULTILINE,
        ),
    ),
    # Bearer tokens in HTTP headers / curl commands
    (
        "bearer_token",
        re.compile(r"(?i)\bbearer\s+[A-Za-z0-9+/=._\-]{20,}"),
    ),
    # Environment-variable-style assignments: SECRET=..., TOKEN=..., PASSWORD=...
    # No \b before the keyword — the prefix (DATABASE_, MY_, etc.) is a word char too.
    (
        "env_secret_assignment",
        re.compile(
            r"(?i)(?:password|passwd|pwd|secret|token|api[_-]?key|"
            r"private[_-]?key|access[_-]?key|auth[_-]?token|client[_-]?secret)"
            r"\s*[=:]\s*[\"']?[^\s\"']{8,}[\"']?"
        ),
    ),
    # Hex-encoded secrets longer than 32 chars following a key indicator
    (
        "hex_secret",
        re.compile(
            r"(?i)\b(?:secret|token|key|password)\s*[=:]\s*[0-9a-f]{32,}"
        ),
    ),
    # Generic uppercase SECRET/TOKEN/CREDENTIAL assignment (shell-style)
    (
        "shell_secret_export",
        re.compile(
            r"(?i)(?:export\s+)?(?:SECRET|TOKEN|CREDENTIAL|PRIVATE)\w*"
            r"\s*=\s*[\"']?[A-Za-z0-9+/=._@!%\-]{16,}[\"']?"
        ),
    ),
]


class RegexSecretRedactor(ISecretRedactor):
    """Production regex-based secret redactor.

    Applies a ranked set of patterns covering common secret formats.
    Custom patterns (from SecurityConfig.redaction_patterns) are compiled
    and merged at construction time. Invalid patterns are logged and skipped.

    Thread-safe: instance state is read-only after __init__.
    """

    def __init__(self, extra_patterns: list[str] | None = None) -> None:
        self._patterns: list[tuple[str, re.Pattern[str]]] = list(_BUILTIN_PATTERNS)
        for raw in extra_patterns or []:
            try:
                compiled = re.compile(raw, re.IGNORECASE)
                self._patterns.append(("custom", compiled))
            except re.error as exc:
                _log.warning(
                    "invalid_redaction_pattern",
                    pattern=raw,
                    error=str(exc),
                )

    # ------------------------------------------------------------------
    # ISecretRedactor
    # ------------------------------------------------------------------

    def redact(self, content: str) -> tuple[str, bool]:
        """Return (redacted_content, was_redacted).

        Replaces each match with ``[REDACTED:<type>]``.
        Raises RedactionError only for unexpected failures — callers must
        treat that as a hard ingestion failure (do not store raw content).
        """
        try:
            result = content
            was_redacted = False
            for name, pattern in self._patterns:
                new, count = pattern.subn(f"[REDACTED:{name}]", result)
                if count:
                    result = new
                    was_redacted = True
                    _log.debug(
                        "secret_redacted",
                        pattern_name=name,
                        occurrences=count,
                    )
            return result, was_redacted
        except Exception as exc:
            _log.error("redaction_failed_unexpectedly", error=str(exc))
            raise RedactionError(f"Redaction failed: {exc}") from exc

    def detect(self, content: str) -> list[str]:
        """Return detected secret type names without modifying content.

        Returns an empty list on any unexpected error rather than raising,
        so callers can treat detection as best-effort.
        """
        try:
            return [name for name, pattern in self._patterns if pattern.search(content)]
        except Exception as exc:
            _log.error("secret_detection_failed", error=str(exc))
            return []
