---
name: ml-model-evaluation
description: "Evaluate SensorFlow anomaly detectors or maintenance forecasts with a leakage-resistant chronological holdout and reproducible metadata."
---

# ML model evaluation

## When to use

Use for features, model training, decision thresholds, drift checks, version identifiers or maintenance projections.

## Required context

Read `src/sensorflow/analytics/detectors.py`, `ml/experiment.py`, `examples/evaluate_models.py` and `docs/reference/analytics.md`. Identify the sensor, physical unit, horizon, synthetic fault labels, seed, sample count and reference baseline.

## Workflow

1. Fix the seed, signal behavior, label definition and chronological split before scoring. Keep lagged inputs strictly earlier than the target. Fit transformations only on training data.
2. Verify that changing future values leaves earlier features and training state unchanged. Check missing windows, zero variance, a short series, drift and a revision or unit change.
3. Compare held-out precision, recall, F1 and false positive rate for labeled anomalies. Compare MAE and RMSE to persistence for forecasts. Report counts, threshold choice, missed faults and unsuitable metrics.
4. Recreate the experiment from stored metadata and compare inference after restart. Verify UI explanations, training data labels and advisory wording. Keep low-performing results visible.

## Verification

Run from the repository root with the relevant locked dependencies installed. See `docs/development/testing.md` for prerequisites.

```sh
uv run --no-sync python examples/evaluate_models.py
uv run --no-sync pytest -q tests/integration/test_models.py tests/unit/test_anomalies.py
make lint typecheck
```

## Expected output

A reproducible evaluation with seed, model and data versions, split, feature windows, baselines, metric denominators, failure examples and appropriate limits.

## Failure handling

Stop comparing results on leakage or inconsistent units. Correct the evaluation, preserve the previous observation and repeat on a fresh chronological split. Do not tune on the test window.

## Safety and authorization

Use synthetic data or a specifically approved private dataset. Never use scores to control a device, claim field reliability or load an unreviewed serialized model.
Keep changes and draft communications local. Obtain explicit authorization for external actions.
