"""Command-line entry point."""

import typer

from sensorflow import __version__

cli = typer.Typer(no_args_is_help=True, help="Acquire, analyze and monitor sensor data.")


@cli.callback()
def root() -> None:
    """Operate SensorFlow on this computer."""


@cli.command("version")
def show_version() -> None:
    """Print the installed package version."""
    typer.echo(f"SensorFlow {__version__}")


def main() -> None:
    cli()
