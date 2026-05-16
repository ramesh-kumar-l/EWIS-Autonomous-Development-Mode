"""EWIS CLI entry point.

Provides the top-level ``ewis`` command group with global options for
workspace and version. All subcommands are imported from ewis.cli.commands.

Usage::

    ewis --help
    ewis --workspace payments ingest terminal "kubectl get pods"
    ewis search "deploy rollback"
    ewis export <workflow-id> --format yaml
    ewis workflows list
"""

from __future__ import annotations

import click

from ewis.__version__ import __version__
from ewis.cli.commands.export import export_command
from ewis.cli.commands.ingest import ingest_group
from ewis.cli.commands.search import search_command
from ewis.cli.commands.workflows import workflows_group
from ewis.cli.context import CLIContext
from ewis.config.settings import EWISConfig


@click.group()
@click.version_option(__version__, "-V", "--version", prog_name="ewis")
@click.option(
    "--workspace",
    "-w",
    default=None,
    envvar="EWIS_WORKSPACE",
    help="Workspace to operate in (overrides config).",
)
@click.pass_context
def cli(ctx: click.Context, workspace: str | None) -> None:
    """EWIS — Engineering Workflow Intelligence SDK.

    Ingest engineering activity, extract reusable workflows,
    and retrieve operational intelligence — all locally.
    """
    ctx.ensure_object(dict)

    try:
        config = EWISConfig()
    except Exception as exc:  # pragma: no cover
        raise click.ClickException(f"Configuration error: {exc}") from exc

    if workspace is not None:
        config = config.model_copy(update={"workspace": workspace})

    ctx.obj = CLIContext(config=config)


cli.add_command(ingest_group)
cli.add_command(search_command)
cli.add_command(export_command)
cli.add_command(workflows_group)
