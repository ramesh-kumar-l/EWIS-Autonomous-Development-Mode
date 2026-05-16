"""EWIS Ingestion Layer — public API.

All concrete ingesters and the secret redactor are exported from here.
Each ingester is a standalone class; callers compose them with a store,
a redactor, and a config.

Typical usage::

    from ewis.ingestion import RegexSecretRedactor, TerminalIngester
    from ewis.config.settings import IngestionConfig
    from ewis.storage.sqlite import SQLiteActivityStore

    store = SQLiteActivityStore(engine)
    redactor = RegexSecretRedactor()
    config = IngestionConfig()
    ingester = TerminalIngester(store, redactor, config, workspace="payments")

    result = ingester.ingest("bash", "kubectl get pods -n prod")
"""

from ewis.ingestion.ai_chat import AIChatIngester
from ewis.ingestion.logs import LogIngester
from ewis.ingestion.redactor import RegexSecretRedactor
from ewis.ingestion.repository import GitCommitIngester, GitDiffIngester
from ewis.ingestion.scripts import ScriptIngester
from ewis.ingestion.terminal import TerminalIngester

__all__ = [
    "RegexSecretRedactor",
    "TerminalIngester",
    "LogIngester",
    "ScriptIngester",
    "AIChatIngester",
    "GitCommitIngester",
    "GitDiffIngester",
]
