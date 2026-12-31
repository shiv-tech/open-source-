# Command reference

In a checkout use `uv run --no-sync sensorflow --help` after a locked sync. In a virtual environment containing the wheel use `sensorflow --help`. Each command supports its own `--help`. The CLI has direct filesystem and database access and is intended for a trusted operator.

| Command | Purpose and options |
| --- | --- |
| `migrate` | Inspect an existing installation without initializing it. Use `--backup-to NEW_DIR` for a [verified upgrade](../deployment/backup.md#managed-upgrade-to-0004). Repeat `--journal-home PATH` for other writers. Use `--verify-backup DIR` alone for an offline check. |
| `init` | Migrate storage when automatic initialization is enabled. `--organization NAME --admin USER` creates a first administrator with an interactive password prompt. The default organization is `local`. |
| `demo` | Serve synthetic data on `127.0.0.1:8765` using separate SQLite storage. Options include `--port`, `--scenario` and `--seed`. Anonymous users have administrative access to the demo. |
| `serve` | Start the authenticated service. Set `--host` and `--port` explicitly if needed. `--local-http` is only for loopback development. |
| `worker` | Consume the configured Kafka topic. Private probes default to `127.0.0.1:8770`. Install the distributed extra and [configure the worker](../deployment/distributed.md) first. |
| `simulate` | Create a finite synthetic history. Use `--scenario motor --seconds 15 --seed 42` or `--file PATH` for a trusted scenario. Includes the sample at zero seconds. |
| `collect FILE` | Subscribe to an authorized read-only adapter using a local YAML file. `--count N` bounds accepted source messages, which can include duplicate IDs. |
| `devices list`, `sensors list` | Print the registered identifiers and labels. |
| `alerts faults` | Inspect deferred checks for `local` as JSON lines. Use `--limit` (1–500, default 100) and `--after RULE_ID`. [Repair procedure](operations.md#repair-a-deferred-check). |
| `alerts list` | Print current and historical episodes as JSON lines. `--limit` defaults to 100. |
| `export --output PATH` | Create a new CSV by default. Choose `--format json` or `--format parquet`. Optional `--sensor-id`, `--start`, `--end`, `--limit` and `--compress`. |
| `schema` | Print a self-contained [JSON Schema for producers](events.md#standalone-producer-schema). No database or server is opened. |
| `validate FILE...` | Check one or more nonempty local CSV, JSON or JSONL archives without storage. Add `--require-ids` to reject missing event IDs. |
| `replay FILE` | Reprocess a trusted uncompressed CSV, JSON or JSONL archive. Register sensors first. Original UUIDs are retained. |
| `retention BEFORE` | Remove measurements and receipt IDs older than an aware timestamp in the past. Requires `--confirm`. Review [retention](../architecture/database-design.md) and take a backup first. |
| `journal` | Show local backlog and failed batch IDs. Use `--retry ID` after inspecting and correcting a failure. |
| `status` | Print database connectivity, device, sensor and stored measurement counts as JSON. |
| `doctor` | Verify SQLite version, database access, packaged scenarios and dashboard availability. Opens and initializes storage. |
| `plugins list` | List local entry-point metadata without importing plugins. |
| `version` | Print the installed version. |

On POSIX, a standalone `collect` process with the default `SIGTERM` disposition cancels its read, closes the adapter and waits for the runtime to shut down. A graceful termination prints `Collection stopped.` and exits with code zero. A completed `--count` run still reports the number of unique readings stored. Embedded callers with a custom handler retain control of the signal. Do not treat the stop message as confirmation of durable storage. Reconcile the [journal and database](../deployment/backup.md) if the database was unavailable or shutdown was interrupted.

`migrate`, `simulate`, the three list commands for devices, sensors and alerts, `alerts faults`, `export`, `replay`, `retention`, `journal` and `status` accept `--demo` to select demonstration storage. Use the same current directory or absolute `SENSORFLOW_HOME` across commands. Most operations address `local`. An explicit organization on `init` does not switch other CLI commands.

## Validate an archive

From the repository root, run the synthetic motor fixture through the same event parser used by replay.

```sh
uv run --locked --no-dev sensorflow validate examples/motor.jsonl --require-ids
```

```json
{"events": 3, "missing": 1, "generated_ids": 0}
```

Supply trusted, uncompressed UTF-8 `.csv`, `.json` or `.jsonl` files up to 32 MiB each. Use a JSON array or one object per nonblank JSONL line. For exported readings the check uses the `raw` object or the CSV `raw_event` field. It ignores derived columns.

- `events` counts all parsed records, including repeated IDs.
- `missing` counts records with `quality` set to `missing` and a null value. A silent sensor contributes no record.
- `generated_ids` counts events where the producer omitted `event_id`. Replay would generate new IDs on each run. Use `--require-ids` in a producer test to catch this before retrying.

To check several files in one process, put the options first and use `--` before the paths. For example, `sensorflow validate --require-ids -- first.jsonl second.csv` checks both files in argument order. The limit and the requirement for at least one record apply to each file. The first error stops the check and identifies the file by position without printing its name. A record count in an error refers to that file alone.

A successful check prints one JSON object with the combined counts to stdout and exits 0. Empty or invalid input, unreadable files and missing IDs in strict mode exit 1 with a diagnostic on stderr and no partial report. The count before a parse failure refers to complete records, which may span several lines. CLI usage errors exit 2.

The check does not read operator settings or open a database. It cannot confirm ID uniqueness, sensor registration, unit compatibility with a destination or the number of rows that would be stored. [Replay](adapters.md#local-replay) validates its own snapshot again. See the [event contract](events.md) for timestamp, quality and metadata rules. The [producer tutorial](../tutorials/producer-ci.md) shows how to run this check with pre-commit and GitHub Actions in another repository.

## A bounded test

```sh
uv run --no-sync sensorflow simulate --scenario water --seconds 12
uv run --no-sync sensorflow status
uv run --no-sync sensorflow export --limit 50 --output water.json --format json
uv run --no-sync sensorflow replay water.json
```

Run this in an empty local workspace. The last step should report zero additions because those IDs are still present. The `journal --age` option adds the oldest buffered age and count of pending events without an admission time. It reads the local journal without contacting the destination. A preexisting export file is never overwritten. The CLI removes an incomplete new export on an error or keyboard interrupt. A hard process termination may still leave a partial file. See the [validated replay snapshot](adapters.md#local-replay) for temporary storage requirements. Dates must include a time zone. Time ranges include the start and exclude the end.

Successful commands exit with status 0. Argument and configuration errors generally exit 2. Runtime errors, including incompatible registrations, use a nonzero status. Check stderr, inspect the journal and reconcile IDs before retrying a partial write. A finite CLI simulation or replay uses direct SQL batches. A running service has a separate live subscriber process, so refresh persisted history after an offline import.
