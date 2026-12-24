# Analytics and model evaluation

## Statistical decisions

Each pipeline stores an optional detector configuration. A static detector compares the processed value against explicit lower and upper bounds. Automatic mode uses the raw limit embedded in the simulated motor scenario when present. Otherwise it computes a modified z-score. The rolling baseline is capped at 256 prior good, ordered samples. Missing and late measurements are excluded. The standalone `Detector.assess` returns a numeric score and a reason only when the configured threshold is exceeded.

| Method | Score and interpretation |
| --- | --- |
| Static | 1 outside the permitted interval, 0 inside |
| Dynamic and z-score | abs(x − prior mean) / prior population standard deviation. Dynamic mode explains the interval mean ± threshold × standard deviation |
| Modified z-score | 0.67448975 × abs(x − prior median) / median absolute deviation |
| IQR | Distance beyond the nearer outer quartile divided by Q3 − Q1. Inside the interquartile interval the score is zero |
| Trend | Absolute least-squares slope in engineering units per sample, including the newly tested point |

For a constant baseline, unchanged measurements score zero. A nonzero residual against negligible spread gets a bounded sentinel score of 1,000,000. Calibrate these rules on independently labeled data. A rule score is not a probability. Time-window summaries count quality flags separately from the good readings used for moments.

## Reproduce the experiment

```sh
uv run --locked --extra ml python examples/evaluate_models.py
uv run --locked --extra ml pytest tests/integration/test_models.py
```

The following results were **measured on a synthetic fixture only** on 2026-12-24 with Python 3.12.14, scikit-learn 1.10.0, NumPy 2.5.5, SciPy 1.18.1 and pandas 3.1.2. Seed 42 generated 600 values centered on 25 with spread 1, a periodic component, Gaussian noise and labeled random spikes. Eight lags leave 592 usable positions. The first 384 positions train the estimator, the next 89 calibrate thresholds, and the last 119 evaluate predictions. The final slice contains just six spikes. A single different decision can move recall by 16.7 percentage points.

| Novelty method | Precision | Recall | F1 | False positive rate |
| --- | ---: | ---: | ---: | ---: |
| Isolation Forest | 0.200 | 0.167 | 0.182 | 0.035 |
| Local Outlier Factor | 0.625 | 0.833 | 0.714 | 0.027 |

Both models fit on the normal part of the training slice. Local Outlier Factor uses novelty mode and training-only standardization. The negative sample score is compared to the configured quantile of normal calibration scores, 0.975 by default. The current value and innovation are available for detection. Input lags can still contain past spikes. Isolation Forest missed five of six injected events.

| One-step forecast | MAE | RMSE |
| --- | ---: | ---: |
| Linear regression | 0.7623 | 1.4825 |
| Random forest | 0.9366 | 1.8265 |
| Last-value persistence | 0.7833 | 1.9417 |

Forecast features use earlier samples only, including the 1, 2 and 8 step lags, the preceding eight-point mean and population deviation, and the last difference. The forecaster observes real previous values during the held-out period. This evaluates one-step predictions. Recursive multi-step error is unknown. The middle slice is reserved to keep the forecast holdout comparable. Changing future data in the tests leaves earlier features and the training coefficients unchanged.

## Versioning, inference and drift

Start `uv run --extra ml sensorflow demo` and POST a configuration to `/api/v1/models/train` with `sensor_id`, `algorithm`, `source`, `samples`, `seed`, `center`, `spread` and `confidence`. Allowed algorithm keys are `isolation_forest`, `local_outlier_factor`, `linear_regression`, `random_forest` and `persistence`. Choose `synthetic` for generated data. Choose `history` for 100–5,000 consecutive good raw measurements. Historical novelty evaluation requires independently supplied boolean `metadata.anomaly_label` on each event and both classes in the holdout. The simulator does not supply ground truth industrial fault labels.

GET `/api/v1/models` lists saved versions. POST a chronological array such as `{"values":[25,24,25,26,25,26,25,24,28]}` to `/api/v1/models/{id}/predict`. The forecast uses the last eight values. Detection also needs the tested ninth value. The absolute difference between the request mean and training mean, divided by training standard deviation with a 1e-9 floor, is a simple drift warning. It cannot identify every change in distribution.

Each ID stores dependency versions, configuration, input snapshot, feature names, split sizes, thresholds and measured metrics. Eight fits are cached per process. A cold cache rebuilds a known model from numeric data. No pickle or executable model uploads are used. Dependency mismatches require a fresh experiment. Training snapshots outlive measurement retention and must be protected.

GET `/api/v1/maintenance/{sensor_id}?upper_limit=75` extrapolates a local linear trend. A null crossing time indicates no rising trend. Zero indicates an already exceeded limit. A short trend can reverse. The calculation has no failure-time validation. All results are advisory. Require domain review, representative failure histories, uncertainty estimates and out-of-time validation on separate equipment before any operational use.
