# Getting help

Start with the [quickstart](README.md), [tutorials](docs/index.md) and [configuration reference](docs/reference/configuration.md). This development preview has no on-call operator or response-time guarantee. For a real process or safety event use the site's approved procedures.

| Symptom | First check |
| --- | --- |
| The command is missing or imports the wrong library | In an isolated checkout run `uv sync --locked`, then `uv run --no-sync sensorflow version`. The distribution is `sensorflow-industrial`. An unrelated package has the import name on PyPI. |
| Only a small monitor appears | Run `make dashboard` and restart the process, or use the reviewed wheel. Check `uv run --no-sync sensorflow doctor`. |
| An archive or count looks empty | The demo uses a separate database. Use `sensorflow status --demo`, confirm the same working directory and check the UTC range and sensor ID. |
| A filter is waiting for samples | Check quality, interval and timestamp gaps. A filter requires a contiguous window. Let the simulation run before retrying. |
| A browser session does not persist | Verify the TLS origin and secure cookies. Use the isolated loopback option only in a local lab. Check the [security guide](docs/architecture/security-design.md). |
| Setup reports that Compose credentials already exist | Keep that file with its volumes. Check [Docker setup](docs/tutorials/docker.md) and [recovery](docs/deployment/backup.md) before replacing anything. |

For an ordinary defect, prepare a sanitized report using the [bug template](.github/ISSUE_TEMPLATE/bug.yml). Include the revision, operating system, exact commands, synthetic scenario and seed, expected outcome, actual outcome and the smallest failing test. Do not share `.env`, session traces, real records, customer names or plant endpoints. Use [private reporting](SECURITY.md) for security concerns.
