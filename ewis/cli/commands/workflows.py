"""CLI commands for browsing stored EWIS workflows."""

from __future__ import annotations

from uuid import UUID

import click
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from ewis.cli.context import CLIContext

_console = Console()
_err = Console(stderr=True)

_CONFIDENCE_COLORS: dict[str, str] = {
    "low": "dim white",
    "medium": "yellow",
    "high": "cyan",
    "certain": "green",
}

_STATUS_COLORS: dict[str, str] = {
    "draft": "dim",
    "validated": "cyan",
    "published": "green",
    "deprecated": "red",
}


def _styled(value: str, color_map: dict[str, str]) -> str:
    color = color_map.get(value, "white")
    return f"[{color}]{value}[/{color}]"


@click.group(name="workflows")
def workflows_group() -> None:
    """Browse and inspect stored workflows."""


@workflows_group.command("list")
@click.option("--limit", default=20, show_default=True, type=int, help="Maximum rows to show.")
@click.option("--offset", default=0, show_default=True, type=int, help="Pagination offset.")
@click.option("--all-workspaces", is_flag=True, default=False, help="Show workflows from all workspaces.")
@click.pass_obj
def workflows_list(obj: CLIContext, limit: int, offset: int, all_workspaces: bool) -> None:
    """List stored workflows in the current workspace."""
    workspace = None if all_workspaces else obj.config.workspace
    workflows = obj.workflow_store.list(limit=min(limit, 200), offset=offset, workspace=workspace)
    total = obj.workflow_store.count(workspace=workspace)

    if not workflows:
        _console.print(
            Panel(
                "[dim]No workflows stored yet.[/dim]\n"
                "Tip: run [bold]ewis ingest[/bold] to add activities.",
                title="[bold]ewis workflows list[/bold]",
            )
        )
        return

    table = Table(
        title=f"Workflows — workspace: [bold]{obj.config.workspace if not all_workspaces else 'all'}[/bold]",
        show_lines=False,
        expand=True,
    )
    table.add_column("ID (short)", style="dim", width=10)
    table.add_column("Name", ratio=3)
    table.add_column("Status", width=12)
    table.add_column("Confidence", width=11)
    table.add_column("Steps", justify="right", width=6)
    table.add_column("Tags", ratio=2)

    for w in workflows:
        short_id = str(w.id)[:8]
        table.add_row(
            short_id,
            w.name,
            _styled(w.status.value, _STATUS_COLORS),
            _styled(w.confidence.value, _CONFIDENCE_COLORS),
            str(len(w.steps)),
            ", ".join(w.tags) if w.tags else "[dim]—[/dim]",
        )

    _console.print(table)
    _console.print(
        f"[dim]Showing {len(workflows)} of {total} total  |  "
        f"Use --offset to paginate  |  "
        f"Full ID: [bold]ewis workflows show <id>[/bold][/dim]"
    )


@workflows_group.command("show")
@click.argument("workflow_id")
@click.pass_obj
def workflows_show(obj: CLIContext, workflow_id: str) -> None:
    """Show full details of a single workflow.

    WORKFLOW_ID accepts full UUIDs or the first 8 characters (short ID).
    """
    # Support short IDs: list all and find a prefix match
    if len(workflow_id) < 36:
        all_workflows = obj.workflow_store.list(limit=10_000, workspace=None)
        matches = [w for w in all_workflows if str(w.id).startswith(workflow_id)]
        if not matches:
            _err.print(Panel(f"[red]Workflow not found:[/red] {workflow_id!r}", title="Error"))
            raise SystemExit(1)
        if len(matches) > 1:
            _err.print(
                Panel(
                    f"[red]Ambiguous short ID:[/red] {workflow_id!r} matches {len(matches)} workflows.\n"
                    "Provide more characters.",
                    title="Error",
                )
            )
            raise SystemExit(1)
        workflow = matches[0]
    else:
        try:
            wid = UUID(workflow_id)
        except ValueError:
            _err.print(
                Panel(f"[red]Invalid workflow ID:[/red] {workflow_id!r}", title="Error")
            )
            raise SystemExit(1)
        workflow = obj.workflow_store.get(str(wid))
        if workflow is None:
            _err.print(Panel(f"[red]Workflow not found:[/red] {workflow_id}", title="Error"))
            raise SystemExit(1)

    lines: list[str] = [
        f"[bold]Name:[/bold]       {workflow.name}",
        f"[bold]ID:[/bold]         {workflow.id}",
        f"[bold]Status:[/bold]     {_styled(workflow.status.value, _STATUS_COLORS)}",
        f"[bold]Confidence:[/bold] {_styled(workflow.confidence.value, _CONFIDENCE_COLORS)}",
        f"[bold]Workspace:[/bold]  {workflow.workspace or '[dim]none[/dim]'}",
        f"[bold]Tags:[/bold]       {', '.join(workflow.tags) if workflow.tags else '[dim]none[/dim]'}",
        f"[bold]Created:[/bold]    {workflow.created_at.strftime('%Y-%m-%d %H:%M UTC')}",
        "",
        f"[bold]Description:[/bold]",
        f"  {workflow.description}",
        "",
        f"[bold]Steps ({len(workflow.steps)}):[/bold]",
    ]
    for step in workflow.steps:
        lines.append(
            f"  [dim]{step.sequence}.[/dim] [{step.activity_type.value}] {step.intent}"
        )
        if step.content:
            preview = step.content[:120].replace("\n", " ")
            if len(step.content) > 120:
                preview += "…"
            lines.append(f"     [dim]{preview}[/dim]")

    _console.print(Panel("\n".join(lines), title="[bold]ewis workflows show[/bold]"))
