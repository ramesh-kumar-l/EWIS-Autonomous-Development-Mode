"""CLI command for searching EWIS workflows."""

from __future__ import annotations

import json

import click
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from ewis.cli.context import CLIContext
from ewis.core.types import ConfidenceLevel, SearchQuery

_console = Console()
_err = Console(stderr=True)

_CONFIDENCE_COLORS: dict[str, str] = {
    "low": "dim white",
    "medium": "yellow",
    "high": "cyan",
    "certain": "green",
}


def _confidence_styled(level: str) -> str:
    color = _CONFIDENCE_COLORS.get(level, "white")
    return f"[{color}]{level}[/{color}]"


@click.command("search")
@click.argument("query")
@click.option("--limit", default=5, show_default=True, type=int, help="Maximum results to return.")
@click.option(
    "--format",
    "output_format",
    default="table",
    show_default=True,
    type=click.Choice(["table", "json"], case_sensitive=False),
    help="Output format.",
)
@click.option(
    "--min-confidence",
    default="low",
    show_default=True,
    type=click.Choice(["low", "medium", "high", "certain"], case_sensitive=False),
    help="Minimum confidence level to include in results.",
)
@click.option("--include-drafts", is_flag=True, default=False, help="Include draft workflows.")
@click.option("--tags", default=None, help="Comma-separated tags to filter by.")
@click.pass_obj
def search_command(
    obj: CLIContext,
    query: str,
    limit: int,
    output_format: str,
    min_confidence: str,
    include_drafts: bool,
    tags: str | None,
) -> None:
    """Search for workflows matching a natural-language query."""
    tag_list = [t.strip() for t in tags.split(",")] if tags else []

    search_query = SearchQuery(
        query=query,
        limit=min(limit, 50),
        min_confidence=ConfidenceLevel(min_confidence),
        tags=tag_list,
        workspace=obj.config.workspace,
        include_drafts=include_drafts,
    )

    retrieval_engine, _ = obj.make_retrieval_engine()
    results = retrieval_engine.search(search_query)

    if not results:
        _console.print(
            Panel(
                "[dim]No workflows matched your query.[/dim]\n"
                "Tip: run [bold]ewis ingest[/bold] to add activities first.",
                title="[bold]ewis search[/bold]",
            )
        )
        return

    if output_format == "json":
        output = [
            {
                "workflow_id": str(r.workflow_id),
                "name": r.workflow.name,
                "description": r.workflow.description,
                "score": round(r.score, 4),
                "confidence": r.confidence.value,
                "matched_terms": r.matched_terms,
                "explanation": r.explanation,
                "steps": len(r.workflow.steps),
                "tags": r.workflow.tags,
            }
            for r in results
        ]
        _console.print(json.dumps(output, indent=2))
        return

    table = Table(
        title=f"Search results for: [bold]{query}[/bold]",
        show_lines=True,
        expand=True,
    )
    table.add_column("#", style="dim", width=3)
    table.add_column("Workflow", style="bold white", ratio=3)
    table.add_column("Score", justify="right", width=7)
    table.add_column("Confidence", width=10)
    table.add_column("Steps", justify="right", width=6)
    table.add_column("Explanation", ratio=4)

    for idx, result in enumerate(results, start=1):
        table.add_row(
            str(idx),
            f"{result.workflow.name}\n[dim]{result.workflow_id}[/dim]",
            f"{result.score:.3f}",
            _confidence_styled(result.confidence.value),
            str(len(result.workflow.steps)),
            result.explanation,
        )

    _console.print(table)
    _console.print(
        f"[dim]Showing {len(results)} of up to {limit} results "
        f"for workspace [bold]{obj.config.workspace}[/bold][/dim]"
    )
