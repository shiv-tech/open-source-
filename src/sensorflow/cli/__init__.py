"""Local administration commands and demo entry point."""

import json
import platform
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime
from itertools import chain
from pathlib import Path
from typing import Annotated, Literal

import typer
import uvicorn
import yaml
from pydantic import ValidationError
from pydantic_settings import SettingsError
from sqlalchemy.exc import SQLAlchemyError

from sensorflow import __version__
from sensorflow.api import WEB, create_app
from sensorflow.core import Settings
from sensorflow.core.ports import InvalidStoredState
from sensorflow.domain import utcnow
from sensorflow.ingestion.journal import JournalUnavailable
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
alerts = typer.Typer(no_args_is_help=True, help="Review alert episodes.")
plugins = typer.Typer(no_args_is_help=True, help="Inspect local SensorFlow extensions.")
cli.add_typer(plugins, name="plugins")
cli.add_typer(alerts, name="alerts")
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
    db = Database(config.db_url, auto_migrate=config.auto_migrate)
    try:
        db.initialize()
        yield db
    finally:
        db.close()


@plugins.command("list")
def plugins_list() -> None:
    """Read entry point metadata without loading any third-party plugin."""
    from sensorflow.plugins import discover

    records = discover()
    if not records:
        typer.echo("No third-party plugins detected. See docs/tutorials/plugin.md.")
    for record in records:
        typer.echo(f"{record.group} {record.name} ({record.distribution})")


@cli.command("version")
def show_version() -> None:
    """Print the installed package version."""
    typer.echo(f"SensorFlow {__version__}")


@cli.command()
def migrate(
    backup_to: Annotated[
        Path | None, typer.Option(help="Back up to a NEW directory, verify and apply.")
    ] = None,
    journal_home: Annotated[
        list[Path] | None,
        typer.Option(help="Additional writer home for the same destination. Repeat as needed."),
    ] = None,
    verify_backup: Annotated[
        Path | None, typer.Option(help="Verify an existing backup offline.")
    ] = None,
    demo: DemoOption = False,
) -> None:
    """Inspect schema and journal coverage. Stop all writers before using --backup-to."""
    from sensorflow.storage import maintenance

    if verify_backup is not None:
        if backup_to is not None or journal_home or demo:
            raise typer.BadParameter("use --verify-backup alone")
        report = maintenance.verify_backup(verify_backup)
    else:
        report = maintenance.migrate(
            Settings(demo=demo), backup_to=backup_to, journal_homes=journal_home or ()
        )
    typer.echo(json.dumps(report))


@cli.command()
def init(
    admin: Annotated[str | None, typer.Option(help="Create the first administrator")] = None,
    organization: str = "local",
) -> None:
    """Create local storage without overwriting existing data."""
    from pydantic import TypeAdapter

    from sensorflow.auth import UserCreate
    from sensorflow.auth.service import create_user
    from sensorflow.domain import Identifier

    organization = TypeAdapter(Identifier).validate_python(organization)
    with database(False) as db:
        db.initialize(organization)
        if admin:
            password = typer.prompt(
                "Administrator password (12 or more characters)",
                hide_input=True,
                confirmation_prompt=True,
            )
            user = UserCreate.model_validate(
                {"username": admin, "password": password, "role": "administrator"}
            )
            create_user(db, organization, user, bootstrap=True)
        typer.echo(f"Initialized SensorFlow in {Settings().home.resolve()}")


@cli.command()
def demo(
    port: Annotated[int, typer.Option(min=1, max=65535)] = 8765,
    scenario: str = "motor",
    seed: Annotated[int, typer.Option(min=0)] = 42,
) -> None:
    """Start a loopback-only simulation, SQLite, WebSockets and dashboard."""
    load_scenario(scenario)  # Reject an invalid name before binding a server or creating storage.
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
        config_settings = Settings(demo=demo)
        for second in range(seconds + 1):
            events = sim.advance(second)
            for index in range(0, len(events), config_settings.batch_size):
                result = db.commit(
                    "local", events[index : index + config_settings.batch_size], config_settings
                )
                count += len(result.readings)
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
    except (SettingsError, yaml.YAMLError) as exc:
        kind = "YAML" if isinstance(exc, yaml.YAMLError) else "environment"
        typer.echo(f"Invalid {kind} settings. Check the configuration and value types.", err=True)
        raise SystemExit(2) from None
    except InvalidStoredState:
        typer.echo(
            "Stored rule requires operator review. Preserve the original event IDs.", err=True
        )
        raise SystemExit(1) from None
    except (SQLAlchemyError, sqlite3.Error, JournalUnavailable):
        typer.echo(
            "Database unavailable. Check the database URL, access and storage directory.", err=True
        )
        raise SystemExit(1) from None
    except ModuleNotFoundError as exc:
        if exc.name not in {"psycopg", "redis", "aiokafka"}:
            raise
        extra = "postgres" if exc.name == "psycopg" else "distributed"
        typer.echo(
            f"Missing optional driver. Install it with uv sync --locked --extra {extra}.", err=True
        )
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

    from sensorflow.cli.collector import run_collector
    from sensorflow.protocols import DriverUnavailable

    configure_logging()
    try:
        saved = asyncio.run(run_collector(file, count))
    except DriverUnavailable as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo("Collection stopped." if saved is None else f"Stored {saved} unique readings.")


@cli.command("export")
def export_data(
    output: Annotated[Path, typer.Option("--output", "-o", dir_okay=False)],
    format: Literal["csv", "json", "parquet"] = "csv",
    sensor_id: str | None = None,
    start: str | None = None,
    end: str | None = None,
    limit: Annotated[int, typer.Option(min=1)] = 100000,
    compress: bool = False,
    demo: DemoOption = False,
) -> None:
    """Export UTC history to a new file. Use ISO timestamps with timezone offsets."""
    from sensorflow.storage.export import encode, selection

    def parse(value: str | None) -> datetime | None:
        if not value:
            return None
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            raise typer.BadParameter("include a timezone, for example 2026-01-01T00:00:00Z")
        return parsed

    with database(demo) as db:
        rows = selection(
            db, "local", sensor_id=sensor_id, start=parse(start), end=parse(end), limit=limit
        )
        with closing(rows):
            stream = output.open("xb")
            try:
                with stream:
                    count = encode(rows, stream, format, compress)
            except BaseException:
                # Exclusive creation succeeded. Remove incomplete data even on Ctrl-C.
                output.unlink(missing_ok=True)
                raise
    typer.echo(f"Exported {count} readings to {output}.")


@cli.command()
def schema() -> None:
    """Print a JSON Schema for one v1 event with an explicit event ID."""
    from sensorflow.protocols.schema import producer_schema

    typer.echo(producer_schema())


@cli.command()
def validate(
    files: Annotated[list[Path], typer.Argument(metavar="FILE...")],
    require_ids: Annotated[
        bool, typer.Option("--require-ids", help="Reject events without an explicit event_id.")
    ] = False,
) -> None:
    """Check one or more local CSV, JSON or JSONL archives without opening a database."""
    from sensorflow.protocols.replay import ArchiveSummary, validate_archive

    total: ArchiveSummary = {"events": 0, "missing": 0, "generated_ids": 0}
    for index, path in enumerate(files, start=1):
        try:
            summary = validate_archive(path, require_ids=require_ids)
        except ValueError as exc:
            if len(files) == 1:
                raise
            raise ValueError(f"archive {index} of {len(files)}: {exc}") from None
        total["events"] += summary["events"]
        total["missing"] += summary["missing"]
        total["generated_ids"] += summary["generated_ids"]
    typer.echo(json.dumps(total))


@cli.command()
def replay(
    file: Annotated[Path, typer.Argument(exists=True, dir_okay=False)], demo: DemoOption = False
) -> None:
    """Replay a trusted local archive into an already registered sensor."""
    from sensorflow.protocols.replay import validated_batches

    settings = Settings(demo=demo)
    saved = total = 0
    with closing(validated_batches(file, settings.batch_size)) as batches:
        # Validate the entire archive before initializing a destination.
        if first := next(batches, None):
            with database(demo) as db:
                for batch in chain((first,), batches):
                    saved += len(db.commit("local", batch, settings).readings)
                    total += len(batch)
    typer.echo(f"Added {saved} readings from {total} events.")


@cli.command()
def retention(
    before: str,
    confirm: Annotated[bool, typer.Option("--confirm")] = False,
    demo: DemoOption = False,
) -> None:
    """Expire local event history and deduplication receipts before a UTC timestamp."""
    from sensorflow.storage.pipeline import purge_history

    if not confirm:
        raise typer.BadParameter("back up the database, then supply --confirm to delete history")
    with database(demo) as db:
        deleted = purge_history(db, "local", datetime.fromisoformat(before))
    typer.echo(f"Expired {deleted} readings.")


@cli.command()
def journal(
    retry: Annotated[int | None, typer.Option(min=1)] = None,
    demo: DemoOption = False,
    age: Annotated[
        bool, typer.Option("--age", help="Include pending age and undated event count.")
    ] = False,
) -> None:
    """Inspect buffered and failed batches. Requeue a failed batch by journal ID."""
    from sensorflow.ingestion.journal import Journal

    spool = Journal(Settings(demo=demo))
    spool.initialize()
    if retry and not spool.retry("local", retry):
        raise typer.BadParameter("no failed local batch matches that ID")
    summary = spool.snapshot("local")
    result: dict[str, object] = {
        "pending": summary.pending,
        "failed": summary.failed,
        "batches": spool.failures("local"),
    }
    if age:
        result["oldest_buffered_seconds"] = summary.oldest_seconds
        result["undated_buffered_events"] = summary.undated
    typer.echo(json.dumps(result))


@alerts.command("faults")
def list_faults(
    demo: DemoOption = False,
    limit: Annotated[int, typer.Option(min=1, max=500)] = 100,
    after: Annotated[str | None, typer.Option(help="Continue after this rule ID.")] = None,
) -> None:
    """Show deferred local alert checks. Stored configuration stays private."""
    from sensorflow.alerts import service

    with database(demo) as db:
        for item in service.timer_faults(db, "local", after=after, limit=limit):
            typer.echo(item.model_dump_json())


@alerts.command("list")
def list_alerts(
    demo: DemoOption = False, limit: Annotated[int, typer.Option(min=1, max=5000)] = 100
) -> None:
    """List the latest alert episodes as JSON lines."""
    from sensorflow.alerts import service

    with database(demo) as db:
        for item in service.list_alerts(db, "local", limit=limit):
            typer.echo(item.model_dump_json())


@cli.command()
def serve(
    host: str | None = None,
    port: Annotated[int | None, typer.Option(min=1, max=65535)] = None,
    local_http: Annotated[
        bool,
        typer.Option("--local-http", help="Allow non-Secure cookies on loopback for development."),
    ] = False,
) -> None:
    """Run the authenticated API and dashboard. Use init --admin first."""
    base = Settings(demo=False)
    config = Settings(
        demo=False,
        host=host or base.host,
        port=port or base.port,
        secure_cookies=False if local_http else base.secure_cookies,
    )
    configure_logging()
    if not config.bootstrap_user:
        from sensorflow.auth.service import list_users

        with database(False) as db:
            if not list_users(db, "local"):
                typer.echo(
                    "No local accounts. Run sensorflow init --admin NAME to create one.", err=True
                )
    uvicorn.run(
        create_app(config),
        host=config.host,
        port=config.port,
        access_log=False,
        proxy_headers=False,
    )


@cli.command()
def worker(
    host: str = "127.0.0.1",
    port: Annotated[int, typer.Option(min=1, max=65535)] = 8770,
) -> None:
    """Consume the configured Kafka topic and expose private health probes."""
    from sensorflow.messaging.service import create_worker

    settings = Settings(demo=False, host=host, port=port)
    configure_logging()
    try:
        app = create_worker(settings)
    except RuntimeError as exc:
        raise typer.BadParameter(str(exc)) from exc
    uvicorn.run(app, host=host, port=port, access_log=False, proxy_headers=False)
