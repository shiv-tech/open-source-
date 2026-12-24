# Local contributor backlog

These are suggestions for future changes. No online issues or assignments have been created. Pick one narrow behavior and use synthetic data. See [verification](testing.md) for commands.

## Small first changes

| Task | Start here | A useful finish |
| --- | --- | --- |
| Explain sensor disconnection with two graphs | `src/sensorflow/simulator/scenarios` and [first sensor](../tutorials/first-sensor.md) | Add a short worked example comparing a missing sample with a period of disconnection. Show timestamps and the resulting quality or absence. Verify with a fixed seed. |
| Add a thermometry example to the calibration guide | [Instrumentation](../reference/instrumentation.md) and `tests/unit/test_instrumentation.py` | Derive a two-point temperature correction from a synthetic ice and warm bath, include dimensions and a reference test for both endpoints and a midpoint. |
| Document one row of a compressed archive | `src/sensorflow/storage/export.py` and [events](../reference/events.md) | Round-trip a missing value, a quoted location and metadata in a temporary gzip archive. Show the same event ID and raw unit after replay. |
| Test keyboard use of the report form | `apps/dashboard/tests` | Select a file, review an invalid input message and return to the format chooser at 390 px. Check focus order and that the message is announced. |
| Describe the local SDK in a notebook | `examples/async_sensors.py` and [SDK](../reference/sdk.md) | Write an executable example using an existing event loop and a finite sample count. Explain where to find the records. Keep notebook outputs and secrets out of the repository. |
| Improve first-run error guidance | `src/sensorflow/cli` and `tests/unit/test_cli.py` | Select one reproducible input error, add an actionable diagnostic and assert a nonzero exit, no traceback for expected errors and no sensitive input in output. |

## Changes that need a design discussion

- Define a journal retention and recovery policy for a disconnected edge host with limited disk. Specify the loss boundary, late policy and an acceptance drill.
- Design an online-compatible second migration and rollback exercise with a populated database. Preserve tenant isolation, receipts, alerts and calibration lineage.
- Evaluate longer chronological fault windows and false alarms per sensor-day using labeled synthetic scenarios. Include a baseline and uncertainty.
- Validate TLS and rolling restart behavior in an independently authorized local cluster with a real Prometheus Operator. Separate infrastructure access from routine source contributions.

For a design change, describe the interface, alternatives, failure behavior, security implications and how a maintainer can verify it. Link a new decision record when changing an established boundary.
