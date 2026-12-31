"""Generate the HTTP and producer contracts without starting a service."""

import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from sensorflow.api import create_app
from sensorflow.core import Settings
from sensorflow.protocols.schema import producer_schema

ROOT = Path(__file__).resolve().parents[1]
OPENAPI = ROOT / "docs/reference/openapi.json"
PRODUCER = ROOT / "examples/producer-js/sensor-event-v1.schema.json"


def schema() -> str:
    with TemporaryDirectory(prefix="sf-schema-") as folder, patch.dict(os.environ, clear=True):
        app = create_app(Settings(home=Path(folder), _env_file=None))
        spec = app.openapi()
        rt = app.state.runtime
        rt.db.close()
        rt.metrics.close()
    return json.dumps(spec, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    check = parser.parse_args().check
    contract = schema()
    for path, contents in ((OPENAPI, contract), (PRODUCER, producer_schema() + "\n")):
        if check:
            if not path.is_file() or path.read_text(encoding="utf-8") != contents:
                raise SystemExit(
                    f"Review {path.relative_to(ROOT)} and run python scripts/export_openapi.py."
                )
        else:
            path.write_text(contents, encoding="utf-8")
    print(
        f"OpenAPI covers {len(json.loads(contract)['paths'])} paths. Producer schema v1 included."
    )


if __name__ == "__main__":
    main()
