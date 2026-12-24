---
name: signal-processing-validation
description: "Check calibration, filtering, FFT and numerical edge cases against independently calculated SensorFlow reference signals."
---

# Signal processing validation

## When to use

Use for changes to units, instrument scaling, filters, statistics, signal routes or chart interpretation.

## Required context

Read `docs/reference/instrumentation.md`, `src/sensorflow/calibration`, `processing/signal.py` and `api/signals.py`. Obtain the intended sample rate, unit, error tolerance, delay, range and input quality assumptions.

## Workflow

1. Derive the expected value and dimensions independently. For a scaled transmitter check low, midpoint, high and invalid span. For spectra use a known-bin sine and verify amplitude, DC and Nyquist treatment.
2. Test finite limits, zero denominators, constant and short signals, sampling gaps, missing values and invalid cutoffs. Never treat a missing reading as an actual zero.
3. Compare Python and optional numerical paths with justified absolute and relative tolerances. Check causality for streaming outputs and startup transients for batch filters.
4. Exercise the HTTP report and check that original timestamps, units and raw history are unchanged. Add the formula, a worked example and any delay or regularity limitation to the reference.

## Verification

Run from the repository root with the relevant locked dependencies installed. See `docs/development/testing.md` for prerequisites.

```sh
uv run --no-sync python examples/filter_signal.py
uv run --no-sync pytest -q tests/unit/test_instrumentation.py tests/property/test_stream.py tests/integration/test_data_api.py
make lint typecheck
```

## Expected output

A table of inputs, expected results, observed errors, tolerances and units linked to tests. Separate pure Python results from optional library comparisons.

## Failure handling

If the result differs, isolate normalization, sample alignment, window size and unit conversions before changing the tolerance. Report a missing numerical extra as untested.

## Safety and authorization

Use synthetic signals and independent arithmetic. Do not derive or recommend equipment protection limits, overwrite original readings or imply calibration certification.
Keep changes and draft communications local. Obtain explicit authorization for external actions.
