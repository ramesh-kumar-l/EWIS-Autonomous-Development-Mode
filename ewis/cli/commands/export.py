"""CLI command for exporting EWIS workflows as playbooks."""

from __future__ import annotations

from pathlib import Path
from uuid import UUID

import click
from rich.console import Console
from rich.panel import Panel
from rich.syntax import Syntax

from ewis.cli.context import CLIContext
from ewis.playbooks import JSONPlaybookGenerator, MarkdownPlaybookGenerator, YAMLPlaybookGenerator

_console = Console()
_err = Console(stderr=True)

_GENERATORS = {
    "markdown": MarkdownPlaybookGenerator,
    "yaml": YAMLPlaybookGenerator,
    "json": JSONPlaybookGenerator,
}

_SYNTAX_LANGS = {
    "markdown": "markdown",
    "yaml": "yaml",
    "json": "json",
}


@click.command("export")
@click.argument("workflow_id")
@click.option(
    "--format",
    "output_format",
    default="markdown",
    show_default=True,
    type=click.Choice(list(_GENERATORS.keys()), case_sensitive=False),
    help="Output format for the playbook.",
)
@click.option(
    "--output",
    "output_path",
    default=None,
    type=click.Path(dir_okay=False, writable=True, path_type=Path),
    help="Write output to FILE instead of stdout.",
)
@click.pass_obj
def export_command(
    obj: CLIContext,
    workflow_id: str,
    output_format: str,
    output_path: Path | None,
) -> None:
    """Export a workflow as a Markdown, YAML, or JSON playbook.

    WORKFLOW_ID is the UUID of the workflow to export. Use
    'ewis workflows list' to find workflow IDs.
    """
    try:
        wid = UUID(workflow_id)
    except ValueError:
        _err.print(
            Panel(
                f"[red]Invalid workflow ID:[/red] {workflow_id!r}\n"
                "Workflow IDs are UUIDs — use [bold]ewis workflows list[/bold] to find one.",
                title="Error",
            )
        )
        raise SystemExit(1)

    workflow = obj.workflow_store.get(str(wid))
    if workflow is None:
        _err.print(
            Panel(
                f"[red]Workflow not found:[/red] {workflow_id}\n"
                "Use [bold]ewis workflows list[/bold] to see available workflows.",
                title="Error",
            )
        )
        raise SystemExit(1)

    generator = _GENERATORS[output_format]()
    playbook = generator.generate(workflow)

    if output_path is not None:
        output_path.write_text(playbook, encoding="utf-8")
        _console.print(
            Panel(
                f"[green]Playbook written to:[/green] [bold]{output_path}[/bold]\n"
                f"Format: {output_format}  |  Workflow: {workflow.name}",
                title="[bold]ewis export[/bold]",
            )
        )
    else:
        lang = _SYNTAX_LANGS[output_format]
        _console.print(Syntax(playbook, lang, theme="monokai", line_numbers=False))
