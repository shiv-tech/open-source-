"""Generate the offline contract using isolated settings. Never start a service."""

import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from sensorflow.api import create_app
from sensorflow.core import Settings

TARGET = Path(__file__).resolve().parents[1] / "docs/reference/openapi.json"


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
    contract = schema()
    if parser.parse_args().check:
        if not TARGET.is_file() or TARGET.read_text(encoding="utf-8") != contract:
            raise SystemExit(
                "API contract changed. Review and run python scripts/export_openapi.py."
            )
    else:
        TARGET.write_text(contract, encoding="utf-8")
    print(f"OpenAPI contract covers {len(json.loads(contract)['paths'])} paths.")


if __name__ == "__main__":
    main()
