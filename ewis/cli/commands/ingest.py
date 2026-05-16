"""CLI commands for ingesting engineering activity into EWIS."""

from __future__ import annotations

from pathlib import Path

import click
from rich.console import Console
from rich.panel import Panel

from ewis.cli.context import CLIContext
from ewis.ingestion import (
    AIChatIngester,
    GitCommitIngester,
    LogIngester,
    RegexSecretRedactor,
    ScriptIngester,
    TerminalIngester,
)
from ewis.intelligence import ActivityWorkflowExtractor, WorkflowDeduplicator

_console = Console()
_err = Console(stderr=True)


def _extract_and_index(ctx: CLIContext, ingester_activity_type) -> int:
    """Extract workflows from stored activities and rebuild keyword index.

    Returns the number of unique workflows written to the store.
    """
    activities = ctx.activity_store.list_by_type(
        ingester_activity_type,
        limit=500,
        workspace=ctx.config.workspace,
    )
    if not activities:
        return 0

    extractor = ActivityWorkflowExtractor()
    raw_workflows = extractor.extract(activities)
    if not raw_workflows:
        return 0

    deduplicator = WorkflowDeduplicator()
    unique = deduplicator.deduplicate(raw_workflows)
    for workflow in unique:
        ctx.workflow_store.save(workflow)

    ctx.rebuild_index()
    return len(unique)


def _success_panel(title: str, activity_id: object, redacted: bool, extracted: int) -> Panel:
    return Panel(
        f"[green]Activity ingested[/green]  id=[bold]{activity_id}[/bold]\n"
        f"Redacted: {redacted}  |  Workflows extracted: {extracted}",
        title=f"[bold]{title}[/bold]",
    )


@click.group(name="ingest")
def ingest_group() -> None:
    """Ingest engineering activity from various sources."""


@ingest_group.command("terminal")
@click.argument("content")
@click.option("--session", default=None, help="Session ID to group related commands.")
@click.pass_obj
def ingest_terminal(obj: CLIContext, content: str, session: str | None) -> None:
    """Ingest a terminal command or shell history entry."""
    redactor = RegexSecretRedactor()
    ingester = TerminalIngester(
        obj.activity_store, redactor, obj.config.ingestion, workspace=obj.config.workspace
    )
    kwargs: dict = {}
    if session:
        kwargs["session_id"] = session
    result = ingester.ingest("terminal", content, **kwargs)
    if result.success:
        extracted = _extract_and_index(obj, ingester.activity_type)
        _console.print(_success_panel("ewis ingest terminal", result.activity_id, result.redacted, extracted))
    else:
        _err.print(Panel(f"[red]Ingestion failed:[/red] {result.error}", title="Error"))
        raise SystemExit(1)


@ingest_group.command("log")
@click.argument("content")
@click.option("--level", default="INFO", show_default=True, help="Log level (INFO, ERROR, WARN).")
@click.pass_obj
def ingest_log(obj: CLIContext, content: str, level: str) -> None:
    """Ingest a log line or block."""
    redactor = RegexSecretRedactor()
    ingester = LogIngester(
        obj.activity_store, redactor, obj.config.ingestion, workspace=obj.config.workspace
    )
    result = ingester.ingest("log", content, level=level)
    if result.success:
        extracted = _extract_and_index(obj, ingester.activity_type)
        _console.print(_success_panel("ewis ingest log", result.activity_id, result.redacted, extracted))
    else:
        _err.print(Panel(f"[red]Ingestion failed:[/red] {result.error}", title="Error"))
        raise SystemExit(1)


@ingest_group.command("script")
@click.argument("file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.pass_obj
def ingest_script(obj: CLIContext, file: Path) -> None:
    """Ingest a script file (shell, Python, etc.)."""
    content = file.read_text(encoding="utf-8", errors="replace")
    redactor = RegexSecretRedactor()
    ingester = ScriptIngester(
        obj.activity_store, redactor, obj.config.ingestion, workspace=obj.config.workspace
    )
    result = ingester.ingest(str(file), content)
    if result.success:
        extracted = _extract_and_index(obj, ingester.activity_type)
        _console.print(
            Panel(
                f"[green]Script ingested[/green]  id=[bold]{result.activity_id}[/bold]\n"
                f"File: {file.name}  |  Redacted: {result.redacted}  |  Workflows extracted: {extracted}",
                title="[bold]ewis ingest script[/bold]",
            )
        )
    else:
        _err.print(Panel(f"[red]Ingestion failed:[/red] {result.error}", title="Error"))
        raise SystemExit(1)


@ingest_group.command("git-commit")
@click.argument("message")
@click.option("--hash", "commit_hash", default=None, help="Git commit hash (40-char SHA).")
@click.option("--author", default="unknown", show_default=True, help="Commit author name.")
@click.pass_obj
def ingest_git_commit(
    obj: CLIContext,
    message: str,
    commit_hash: str | None,
    author: str,
) -> None:
    """Ingest a git commit message."""
    redactor = RegexSecretRedactor()
    ingester = GitCommitIngester(
        obj.activity_store, redactor, obj.config.ingestion, workspace=obj.config.workspace
    )
    kwargs: dict = {"author": author}
    if commit_hash:
        kwargs["commit_hash"] = commit_hash
    result = ingester.ingest("git", message, **kwargs)
    if result.success:
        extracted = _extract_and_index(obj, ingester.activity_type)
        _console.print(_success_panel("ewis ingest git-commit", result.activity_id, result.redacted, extracted))
    else:
        _err.print(Panel(f"[red]Ingestion failed:[/red] {result.error}", title="Error"))
        raise SystemExit(1)


@ingest_group.command("ai-chat")
@click.argument("content")
@click.option("--model", default="unknown", show_default=True, help="AI model identifier.")
@click.pass_obj
def ingest_ai_chat(obj: CLIContext, content: str, model: str) -> None:
    """Ingest an AI chat session or exchange."""
    redactor = RegexSecretRedactor()
    ingester = AIChatIngester(
        obj.activity_store, redactor, obj.config.ingestion, workspace=obj.config.workspace
    )
    result = ingester.ingest("ai_chat", content, model=model)
    if result.success:
        extracted = _extract_and_index(obj, ingester.activity_type)
        _console.print(_success_panel("ewis ingest ai-chat", result.activity_id, result.redacted, extracted))
    else:
        _err.print(Panel(f"[red]Ingestion failed:[/red] {result.error}", title="Error"))
        raise SystemExit(1)
