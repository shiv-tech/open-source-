"""Only for the randomly named disposable project in scripts/compose_upgrade.py."""

import os
from contextlib import closing
from pathlib import Path

from sqlalchemy import inspect

from sensorflow.core import Settings
from sensorflow.domain import SensorEvent, utcnow
from sensorflow.ingestion.journal import Journal
from sensorflow.storage import Database
from sensorflow.storage.migrate import upgrade


def main() -> None:
    if os.environ.get("SF_TEST_EMPTY_COMPOSE_DB") != "1" or os.getuid() != 10001:
        raise RuntimeError("use make compose-upgrade-test in an isolated Docker lab")
    cfg = Settings(_env_file=None)
    homes = (cfg.home, Path("/var/lib/collector"))
    journals = [Journal(cfg.model_copy(update={"home": home})) for home in homes]
    if cfg.auto_migrate or cfg.external_notifications or any(j.path.exists() for j in journals):
        raise RuntimeError("expected guarded startup and new journal volumes")
    with closing(Database(cfg.db_url, auto_migrate=False)) as db:
        url = db.engine.url
        if (url.host, url.database, url.username) != ("db", "sensorflow", "sensorflow_app"):
            raise RuntimeError("expected the private Compose lab")
        with db.engine.begin() as conn:
            if inspect(conn).get_table_names():
                raise RuntimeError("refusing a nonempty schema")
            upgrade(conn, "0003")
    for index, journal in enumerate(journals):
        journal.initialize()
        event = SensorEvent(
            device_id="fixture",
            sensor_id=f"temperature-{index}",
            sensor_type="temperature",
            timestamp=utcnow(),
            value=22 + index,
            unit="C",
        )
        journal.write("local", [event])
        assert journal.counts() == (1, 0)


if __name__ == "__main__":
    main()
