"""Generate single-use credentials for a local Compose project. Never echo them."""

import os
import secrets
from pathlib import Path

DEFAULT = Path(".sensorflow/compose.env")


def create(path: Path = DEFAULT) -> dict[str, str]:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    names = (
        "DB_ROOT",
        "DB_APP",
        "ADMIN",
        "REDIS",
        "MQTT_READ",
        "MQTT_FIXTURE",
        "METRICS",
        "GRAFANA",
    )
    values = {"SF_LOCAL_" + name: secrets.token_hex(24) for name in names}
    with os.fdopen(os.open(path, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600), "w") as stream:
        for name, value in values.items():
            stream.write(f"{name}={value}\n")
    return values


if __name__ == "__main__":
    try:
        create()
    except FileExistsError:
        raise SystemExit(
            f"{DEFAULT} already exists. Keep the existing file with its volumes."
        ) from None
    print(f"Saved private local credentials to {DEFAULT}. Do not commit or share this file.")
