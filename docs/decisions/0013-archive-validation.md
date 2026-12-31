# ADR 0013 · Validate an archive independently of its destination

**Proposed for the development preview.**

A producer may need to check a fixture in CI before a matching SensorFlow installation exists. Running replay to check the format can initialize storage and commit data. Validating only the JSON structure would miss rules such as the relationship between a missing measurement and its quality.

## Decision

Expose [a CLI command](../reference/cli.md#validate-an-archive) and [a Python function](../reference/sdk.md#check-a-producer-fixture) over the existing replay reader. Read the entire input before returning counts. Reject empty inputs so a broken exporter cannot silently pass a producer check. Detect omitted IDs on each parsed event before serialization fills in the defaults. A strict check requires supplied IDs, including on retry records.

The command checks local files in order and reports totals only if all pass. A [pre-commit hook](https://pre-commit.com/) can pass several paths to one process. Use an argument separator before the paths and run the installed module in Python isolated mode so a module in the producer checkout cannot shadow SensorFlow. Match only fixture files under `fixtures/sensorflow/` by default.

The command does not construct application settings, connect to storage, reserve IDs or write a normalized archive. Report aggregate counts and sanitized errors. Keep per-record values and paths out of validation diagnostics.

## Independent producers

Generate the [standalone producer schema](../reference/events.md#standalone-producer-schema) from the validation model. Require an explicit ID for this profile, describe the relationship between missing values and quality, and include the metadata text bound. Preserve the API's existing ID defaults. A shared set of synthetic inputs exercises the profile with Ajv and the strict replay reader. The example uses a separate private npm project so its validator stays out of the Python and dashboard runtimes.

## Limits and compatibility

The reader retains its existing input limit and a single record can still be large. The summary keeps no set of identifiers. It cannot distinguish retries from conflicting reuse of one ID. A successful check describes the bytes read at that time. It gives no assurance that later input, registration, units, retention or late-data policy will allow a commit.

Replay keeps its own [validated snapshot](../reference/adapters.md#local-replay), generated defaults and empty-input behavior. Removing the new command and helper leaves stored data and replay semantics unchanged.
