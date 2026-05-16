"""AI chat conversation ingester.

Handles transcripts from AI assistants: Claude, ChatGPT, GitHub Copilot,
Gemini, and others. Supports both structured JSON (OpenAI API format with
a "messages" array) and plain-text conversation transcripts.

Accepted sources: "claude", "chatgpt", "gpt-4", "copilot", "gemini",
"ai_chat", "llm", "assistant", "openai", or any source containing "chat"
or "llm".
"""

from __future__ import annotations

import json
import re
from typing import Any

from ewis.core.logging import get_logger
from ewis.core.types import ActivityType
from ewis.ingestion.base import BaseIngester

_log = get_logger(__name__)

_AI_SOURCES: frozenset[str] = frozenset({
    "claude", "chatgpt", "gpt-4", "gpt-4o", "gpt-3.5-turbo",
    "copilot", "gemini", "bard", "mistral", "llama", "ollama",
    "ai_chat", "llm", "assistant", "openai", "anthropic",
})

# Matches role prefixes in plain-text transcripts: "User:", "Assistant:", etc.
_ROLE_LINE_RE = re.compile(
    r"^(?P<role>user|assistant|system|human|ai|bot)\s*:\s*",
    re.IGNORECASE | re.MULTILINE,
)

_VALID_ROLES = frozenset({"user", "assistant", "system", "human", "ai", "bot"})


class AIChatIngester(BaseIngester):
    """Ingest AI conversation transcripts as AI_CHAT activities."""

    @property
    def activity_type(self) -> ActivityType:
        return ActivityType.AI_CHAT

    def can_handle(self, source: str) -> bool:
        lower = source.lower()
        return lower in _AI_SOURCES or "chat" in lower or "llm" in lower

    # ------------------------------------------------------------------
    # BaseIngester hooks
    # ------------------------------------------------------------------

    def _parse_metadata(self, source: str, content: str, **kwargs: Any) -> dict[str, Any]:
        meta: dict[str, Any] = {"ai_source": source}

        if model := kwargs.get("model"):
            meta["model"] = str(model)
        if conversation_id := kwargs.get("conversation_id"):
            meta["conversation_id"] = str(conversation_id)

        # Try structured JSON (OpenAI-style API payload)
        parsed = _try_json(content)
        if parsed is not None:
            meta["structured"] = True
            if "role" in parsed:
                meta["role"] = _normalise_role(str(parsed["role"]))
            elif role := kwargs.get("role"):
                meta["role"] = _normalise_role(str(role))
            if "model" in parsed and "model" not in meta:
                meta["model"] = str(parsed["model"])
            if messages := parsed.get("messages"):
                meta["turn_count"] = len(messages)
                meta["roles_present"] = list({m.get("role", "") for m in messages if isinstance(m, dict)})
            return meta

        # List of message dicts
        parsed_list = _try_json_list(content)
        if parsed_list is not None:
            meta["structured"] = True
            meta["turn_count"] = len(parsed_list)
            meta["roles_present"] = list({
                m.get("role", "") for m in parsed_list if isinstance(m, dict)
            })
            return meta

        # Plain-text transcript
        meta["structured"] = False
        meta["char_count"] = len(content)
        turns = _ROLE_LINE_RE.findall(content)
        if turns:
            meta["turn_count"] = len(turns)
            meta["roles_present"] = list({r.lower() for r in turns})
        # Role from kwargs or first detected role label
        if role := kwargs.get("role"):
            meta["role"] = _normalise_role(str(role))
        else:
            m = _ROLE_LINE_RE.match(content.strip())
            meta["role"] = _normalise_role(m.group("role")) if m else "unknown"

        return meta


# ------------------------------------------------------------------
# Module helpers
# ------------------------------------------------------------------

def _try_json(content: str) -> dict[str, Any] | None:
    stripped = content.strip()
    if not stripped.startswith("{"):
        return None
    try:
        parsed = json.loads(stripped)
        return parsed if isinstance(parsed, dict) else None
    except (json.JSONDecodeError, ValueError):
        return None


def _try_json_list(content: str) -> list[Any] | None:
    stripped = content.strip()
    if not stripped.startswith("["):
        return None
    try:
        parsed = json.loads(stripped)
        return parsed if isinstance(parsed, list) else None
    except (json.JSONDecodeError, ValueError):
        return None


def _normalise_role(raw: str) -> str:
    lower = raw.lower()
    mapping = {"human": "user", "ai": "assistant", "bot": "assistant"}
    return mapping.get(lower, lower) if lower in _VALID_ROLES or lower in mapping else "unknown"
