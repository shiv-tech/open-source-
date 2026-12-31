# Check sensor data in GitHub Actions

A device adapter can accidentally drop event IDs, convert numbers to strings or omit a time zone when its export code changes. Test a small synthetic archive from the producer before sending any data to SensorFlow.

## Try the check locally

From a SensorFlow checkout, use the [sample file](https://github.com/shiv-tech/open-source-/blob/a1952bdd65c8f54a1e8b7b75d2b3d7b13ef46411/examples/motor.jsonl) with Python 3.12 and [uv](https://docs.astral.sh/uv/).

```sh
uv run --locked --no-dev sensorflow validate examples/motor.jsonl --require-ids
```

The virtual motor reports 22.4 °C, one missing reading, then 22.8 °C. The result counts the missing observation as a record.

```json
{"events": 3, "missing": 1, "generated_ids": 0}
```

Copy the file and remove the `event_id` property from the first object in the copy. Leave the JSON valid. Run the same command against the copy. Strict mode exits 1. Without `--require-ids` the count of generated IDs rises to one. Replaying a record with no ID can create a second measurement on retry.

## Use the action in a producer repository

Save the original sample as `fixtures/motor.jsonl` in a test repository, or have the producer generate a synthetic fixture there. Keep plant data, private endpoints, credentials and production logs off hosted runners. Review the [action source](https://github.com/shiv-tech/open-source-/blob/a1952bdd65c8f54a1e8b7b75d2b3d7b13ef46411/action.yml) and its dependencies before use. The example pins a development commit.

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
      - uses: shiv-tech/open-source-@a1952bdd65c8f54a1e8b7b75d2b3d7b13ef46411
        id: motor
        with:
          archive: fixtures/motor.jsonl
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
