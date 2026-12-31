# Contributor backlog

These are suggested changes. Check [open issues](https://github.com/shiv-tech/open-source-/issues) and [current pull requests](https://github.com/shiv-tech/open-source-/pulls) before starting. Pick one narrow behavior and use synthetic data. See the [first contribution guide](https://github.com/shiv-tech/open-source-/blob/main/CONTRIBUTING.md#first-contribution) and [verification commands](testing.md).

## Small first changes

### Explain a sequence gap

Start with the [producer example](../tutorials/producer-ci.md). Write a short test that removes the second record in a temporary copy. Compare its summary with the original. The shortened file contains two good readings and no explicit missing record. Show why a consumer that expects consecutive sequence numbers needs a separate gap check. Keep the validator's behavior unchanged.

Run `uv run --locked pytest -q tests/unit/test_archive_validation.py`. Include both expected JSON summaries and a link to the [sequence contract](../reference/events.md) in the tutorial.

### Verify a temperature correction

Start with [issue #2](https://github.com/shiv-tech/open-source-/issues/2).

Use two synthetic reference baths at 0 °C and 50 °C with indicated temperatures of 1 °C and 49 °C. Show the calibration formula in the [instrumentation guide](../reference/instrumentation.md) and verify that an indicated 25 °C maps to 25 °C. Test the endpoints too. Explain which values are measured and which are references.

Run `uv run --locked pytest -q tests/unit/test_instrumentation.py`. Check that the worked example and the assertions use the same units.

### More ideas

| Task | Start here | A useful finish |
| --- | --- | --- |
| [Compare missing readings and disconnections in two timelines](https://github.com/shiv-tech/open-source-/issues/3) | `src/sensorflow/simulator/scenarios` and [first sensor](../tutorials/first-sensor.md) | Add a short worked example comparing a missing sample with a period of disconnection. Show timestamps and the resulting quality or absence. Verify with a fixed seed. |
| Document one row of a compressed archive | `src/sensorflow/storage/export.py` and [events](../reference/events.md) | Round-trip a missing value, a quoted location and metadata in a temporary gzip archive. Show the same event ID and raw unit after replay. |
| [Test keyboard recovery after a report error](https://github.com/shiv-tech/open-source-/issues/4) | `apps/dashboard/tests` | Select a file, review an invalid input message and return to the format chooser at 390 px. Check focus order and that the message is announced. |
| Describe the local SDK in a notebook | `examples/async_sensors.py` and [SDK](../reference/sdk.md) | Write an executable example using an existing event loop and a finite sample count. Explain where to find the records. Keep notebook outputs and secrets out of the repository. |
| Improve first-run error guidance | `src/sensorflow/cli` and `tests/unit/test_cli.py` | Select one reproducible input error, add an actionable diagnostic and assert a nonzero exit, no traceback for expected errors and no sensitive input in output. |

## Changes that need a design discussion

- Define a journal retention and recovery policy for a disconnected edge host with limited disk. Specify the loss boundary, late policy and an acceptance drill.
- Design a rolling upgrade and rollback rehearsal beyond the current [offline upgrade](../deployment/backup.md#managed-upgrade-to-0004). Preserve tenant isolation, receipts, alerts and calibration lineage across mixed application versions.
- Evaluate longer chronological fault windows and false alarms per sensor-day using labeled synthetic scenarios. Include a baseline and uncertainty.
- Validate TLS and rolling restart behavior in an independently authorized local cluster with a real Prometheus Operator. Separate infrastructure access from routine source contributions.

For a design change, describe the interface, alternatives, failure behavior, security implications and how a maintainer can verify it. Link a new decision record when changing an established boundary.
