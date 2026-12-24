"""Local administration commands and demo entry point."""

import json
import platform
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated

import typer
import uvicorn
from pydantic import ValidationError

from sensorflow import __version__
from sensorflow.api import WEB, create_app
from sensorflow.core import Settings
from sensorflow.domain import Reading, utcnow
from sensorflow.observability.logging import configure_logging
from sensorflow.simulator import Simulation, load_scenario, scenario_names
from sensorflow.storage import Database

cli = typer.Typer(
    no_args_is_help=True,
    help="Acquire, analyze and monitor sensor data.",
    pretty_exceptions_show_locals=False,
)
devices = typer.Typer(no_args_is_help=True, help="Inspect registered devices.")
sensors = typer.Typer(no_args_is_help=True, help="Inspect registered sensors.")
cli.add_typer(devices, name="devices")
cli.add_typer(sensors, name="sensors")
DemoOption = Annotated[
    bool, typer.Option("--demo", help="Use the separate local demonstration database.")
]


@cli.callback()
def root() -> None:
    """Operate SensorFlow on this computer."""


@contextmanager
def database(demo: bool) -> Iterator[Database]:
    config = Settings(demo=demo)
    config.home.mkdir(parents=True, exist_ok=True, mode=0o700)
    db = Database(config.db_url)
    try:
        db.initialize()
        yield db
    finally:
        db.close()


@cli.command("version")
def show_version() -> None:
    """Print the installed package version."""
    typer.echo(f"SensorFlow {__version__}")


@cli.command()
def init() -> None:
    """Create local storage without overwriting existing data."""
    with database(False):
        typer.echo(f"Initialized SensorFlow in {Settings().home.resolve()}")


@cli.command()
def demo(
    port: Annotated[int, typer.Option(min=1, max=65535)] = 8765,
    scenario: str = "motor",
    seed: Annotated[int, typer.Option(min=0)] = 42,
) -> None:
    """Start a loopback-only simulation, SQLite, WebSockets and dashboard."""
    config = Settings(demo=True, host="127.0.0.1", port=port, scenario=scenario, seed=seed)
    configure_logging()
    app = create_app(config)
    typer.echo(f"Simulated data only · http://{config.host}:{port} · stop with Ctrl-C")
    uvicorn.run(app, host=config.host, port=port, access_log=False, proxy_headers=False)


@cli.command()
def simulate(
    scenario: str = "motor",
    seconds: Annotated[int, typer.Option(min=0, max=86400)] = 10,
    seed: Annotated[int, typer.Option(min=0)] = 42,
    file: Annotated[Path | None, typer.Option(exists=True, dir_okay=False)] = None,
    demo: DemoOption = False,
) -> None:
    """Generate a finite historical batch from built-in or trusted YAML signals."""
    from datetime import timedelta

    config = load_scenario(file or scenario)
    sim = Simulation(config, seed, utcnow() - timedelta(seconds=seconds))
    count = 0
    with database(demo) as db:
        db.register("local", config.devices, [s.definition() for s in config.signals])
        for second in range(seconds + 1):
            rows = [Reading(raw=e, value=e.value, unit=e.unit) for e in sim.advance(second)]
            count += len(db.store("local", rows))
    typer.echo(f"Stored {count} simulated measurements from {config.name}.")


@devices.command("list")
def list_devices(demo: DemoOption = False) -> None:
    """List devices as JSON lines."""
    with database(demo) as db:
        for device in db.list_devices("local"):
            typer.echo(device.model_dump_json())


@sensors.command("list")
def list_sensors(demo: DemoOption = False) -> None:
    """List registered sensors and engineering units as JSON lines."""
    with database(demo) as db:
        for sensor in db.list_sensors("local"):
            typer.echo(sensor.model_dump_json())


@cli.command()
def status(demo: DemoOption = False) -> None:
    """Inspect local storage and retained event counts."""
    with database(demo) as db:
        typer.echo(
            json.dumps(
                {
                    "database": db.ping(),
                    "devices": len(db.list_devices("local")),
                    "sensors": len(db.list_sensors("local")),
                    "measurements": db.count("local"),
                }
            )
        )


@cli.command()
def doctor() -> None:
    """Check runtime prerequisites, storage access and dashboard build."""
    typer.echo(f"Python {platform.python_version()} · SQLite {sqlite3.sqlite_version}")
    if sqlite3.sqlite_version_info < (3, 35, 0):
        typer.echo("SQLite 3.35 or newer is required for RETURNING.", err=True)
        raise typer.Exit(1)
    with database(False) as db:
        db.ping()
    typer.echo(f"Storage OK · {len(scenario_names())} scenarios")
    typer.echo(
        "Dashboard built"
        if (WEB / "index.html").exists()
        else "Basic monitor available. Run make dashboard for the full UI."
    )


def main() -> None:
    try:
        cli()
    except ValidationError as exc:
        typer.echo("Configuration error: " + exc.errors()[0]["msg"], err=True)
        raise SystemExit(2) from None
    except (ValueError, OSError) as exc:
        typer.echo(f"SensorFlow: {exc}", err=True)
        raise SystemExit(1) from None


@cli.command()
def collect(
    file: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    count: Annotated[int | None, typer.Option(min=1)] = None,
) -> None:
    """Read an explicitly authorized source. Stop at COUNT messages or Ctrl-C."""
    import asyncio

    from sensorflow.protocols.collect import collect as run_source
    from sensorflow.protocols.collect import load_source

    configure_logging()
    saved = asyncio.run(run_source(load_source(file), count=count))
    typer.echo(f"Stored {saved} unique readings.")
