"""Run the real CLI against disposable storage, isolated from operator configuration."""

import os
import sys
from tempfile import TemporaryDirectory

from sensorflow.cli import main
from sensorflow.core import Settings


def start() -> None:
    if sys.argv[1:] not in (
        ["demo", "--port", "18765"],
        ["serve", "--local-http", "--port", "18766"],
    ):
        raise SystemExit("Only the two loopback Playwright servers are supported.")
    test_password = os.environ.get("SENSORFLOW_TEST_PASSWORD")
    for name in tuple(os.environ):
        if name.upper().startswith("SENSORFLOW_"):
            del os.environ[name]
    Settings.model_config["env_file"] = None
    if sys.argv[1] == "serve":
        if not test_password:
            raise SystemExit("Supply a temporary browser test password.")
        os.environ["SENSORFLOW_BOOTSTRAP_USER"] = "root"
        os.environ["SENSORFLOW_BOOTSTRAP_PASSWORD"] = test_password
    with TemporaryDirectory(prefix="sf-browser-") as directory:
        os.environ["SENSORFLOW_HOME"] = directory
        main()


if __name__ == "__main__":
    start()
