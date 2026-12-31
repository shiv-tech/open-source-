# Check sensor data before commit and in CI

A device adapter can accidentally drop event IDs, convert numbers to strings or omit a time zone when its export code changes. Test a small synthetic archive from the producer before sending any data to SensorFlow.

## Try the check locally

From a SensorFlow checkout, use the [sample file](https://github.com/shiv-tech/open-source-/blob/b7e42047bf275e5cfb74728f389bf4f62a2c1d59/examples/motor.jsonl) with Python 3.12 and [uv](https://docs.astral.sh/uv/).

```sh
uv run --locked --no-dev sensorflow validate examples/motor.jsonl --require-ids
```

The virtual motor reports 22.4 °C, one missing reading, then 22.8 °C. The result counts the missing observation as a record.

```json
{"events": 3, "missing": 1, "generated_ids": 0}
```

Copy the file and remove the `event_id` property from the first object in the copy. Leave the JSON valid. Run the same command against the copy. Strict mode exits 1. Without `--require-ids` the count of generated IDs rises to one. Replaying a record with no ID can create a second measurement on retry.

## Produce events with JavaScript

Use Node.js 24 with npm. From the SensorFlow repository root, install the private example's dependencies, run its tests and save three synthetic readings to a new file in a disposable working directory.

```sh
npm --prefix examples/producer-js ci --ignore-scripts
npm --prefix examples/producer-js test
node examples/producer-js/example.mjs > pump.jsonl
```

The output is a 12.5 L/min reading, a missing sample and a measured zero. The example reuses the ID of each simulated observation on retry. From the same directory, check the file with the Python CLI.

```sh
uv run --locked --no-dev sensorflow validate --require-ids pump.jsonl
```

Expect `{"events": 3, "missing": 1, "generated_ids": 0}`. In a temporary copy, change the missing value to zero and leave its quality unchanged. The validator should reject that record. A genuine zero needs a numeric reading with a compatible quality.

To exercise the other end of the connection, run the Python consumer on the unchanged pump fixture.

```sh
uv run --locked --no-dev python -I examples/producer-js/consume.py pump.jsonl
```

The consumer registers the simulated device and its flow sensor in a temporary SQLite database. It uses the [stream SDK](../reference/sdk.md#integrate-a-stream) to import the sample, reopens the database and imports the same events again. Expect `{"first_inserted": 3, "retry_inserted": 0, "stored": 3}`. It checks that the original readings survived the retry and then discards the database. For this exercise use only the three synthetic samples, up to 16 KiB. A running installation needs to [retain receipts](../architecture/database-design.md#migrations-and-retention) for the duration of the retry window.

In another copy, give the last event the first event's ID. The structural check still passes because both IDs are valid. The consumer rejects the result because fewer than three distinct observations were saved.

For a separate Node.js project, copy the `examples/producer-js` directory, run `npm ci --ignore-scripts` there and import `isSensorEvent` from `./validate.mjs`. Check each parsed event before serialization. For another language, copy the [standalone schema](../reference/events.md#standalone-producer-schema) and enable format validation. Pin a reviewed SensorFlow revision and rerun the shared test cases when upgrading.

## Check staged files with pre-commit

In a separate producer repository, place the [synthetic sample](https://github.com/shiv-tech/open-source-/blob/b7e42047bf275e5cfb74728f389bf4f62a2c1d59/examples/motor.jsonl) at `fixtures/sensorflow/motor.jsonl`. Use [pre-commit](https://pre-commit.com/) and Python 3.12. Review the [hook manifest](https://github.com/shiv-tech/open-source-/blob/b7e42047bf275e5cfb74728f389bf4f62a2c1d59/.pre-commit-hooks.yaml) and the pinned development revision before use. Add this entry to the `repos` list in the producer's `.pre-commit-config.yaml`.

```yaml
repos:
  - repo: https://github.com/shiv-tech/open-source-.git
    rev: b7e42047bf275e5cfb74728f389bf4f62a2c1d59
    hooks:
      - id: sensorflow-validate
        language_version: python3.12
```

Stage the sample and run the hook once. Install it in this producer checkout only if you want it to run on future commits.

```sh
git add fixtures/sensorflow/motor.jsonl
pre-commit run sensorflow-validate --verbose
pre-commit install
```

The hook requires explicit event IDs. It selects regular `.jsonl`, `.json` and `.csv` files under `fixtures/sensorflow/`. To check another directory, set `files` on the hook to a narrow pattern such as `'^tests/telemetry/.*\.jsonl$'`. An unrelated JSON file elsewhere is ignored. A skipped hook means no staged files matched. Remove an ID in a copy, stage it and run the check again to see the failure. To isolate a problem, pass `--files` followed by one matching path.

Pre-commit installs the project into a separate environment using its Python dependency ranges. First installation needs network access. The hook runs Python in isolated mode and leaves the files unchanged. Success reports totals per invocation. Pre-commit may split large sets of files into several invocations. For a locked environment, use the checkout command above or the action below.

## Use the action in a producer repository

Save the original sample as `fixtures/sensorflow/motor.jsonl` in a test repository, or have the producer generate a synthetic fixture there. Keep plant data, private endpoints, credentials and production logs off hosted runners. Review the [action source](https://github.com/shiv-tech/open-source-/blob/b7e42047bf275e5cfb74728f389bf4f62a2c1d59/action.yml) and its dependencies before use. The example pins a development commit.

Create `.github/workflows/check-events.yml` in the producer repository.

```yaml
name: Check sensor events
on: [pull_request]

permissions:
  contents: read

jobs:
  events:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803
        with:
          persist-credentials: false
      - uses: shiv-tech/open-source-@b7e42047bf275e5cfb74728f389bf4f62a2c1d59
        id: motor
        with:
          archive: fixtures/sensorflow/motor.jsonl
          require-ids: "true"
      - name: Check this fixture's expected coverage
        env:
          EVENTS: ${{ steps.motor.outputs.events }}
          MISSING: ${{ steps.motor.outputs.missing }}
        run: |
          test "$EVENTS" = 3
          test "$MISSING" = 1
```

Change the two count assertions to match the data your producer promises. For a variable-length stream, use the action alone or assert a meaningful minimum. To catch changes in an exporter, generate the file in the job before this step. A static example only exercises that example.

## Inputs and outputs

| Name | Meaning |
| --- | --- |
| `archive` | Required path relative to the caller's checkout. The resolved file must stay in the workspace. Use one UTF-8 `.csv`, `.json` or `.jsonl` file up to 32 MiB. |
| `require-ids` | Optional string, `"true"` or `"false"`. Defaults to `"false"`. |
| `events`, `missing`, `generated_ids` | Decimal count outputs on success. Empty files and validation errors fail the step before it writes outputs. |

The action runs on Linux with Bash. It sets up uv and runs Python 3.12 with SensorFlow's locked core dependencies in an isolated environment. Initial setup needs network access. No database, device, dashboard build or additional secret is required. The action prints aggregate counts and adds no artifact upload step.

A supplied ID can be repeated. The [validator](../reference/cli.md#validate-an-archive) checks event structure and presence of IDs in strict mode. Test uniqueness, expected sampling cadence and [destination behavior](../reference/adapters.md#local-replay) separately. For private archives, run the [Python check](../reference/sdk.md#check-a-producer-fixture) on an approved local machine.
