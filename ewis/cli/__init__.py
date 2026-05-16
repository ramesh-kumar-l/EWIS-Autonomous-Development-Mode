"""CLI entry points — Click-based command interface.

Public API::

    from ewis.cli.main import cli

    if __name__ == "__main__":
        cli()
"""

from ewis.cli.main import cli

__all__ = ["cli"]
