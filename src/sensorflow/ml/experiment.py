"""Fit only on past data. Rebuild known estimators from bounded numeric snapshots."""

import math
import random
import statistics
from dataclasses import dataclass
from functools import lru_cache
from importlib import import_module
from importlib.metadata import PackageNotFoundError, version
from typing import Any
from uuid import uuid4

from sqlalchemy import insert, select

from sensorflow.domain import Quality, utcnow
from sensorflow.ml import LAGS, NOVELTY, Experiment, Inference, ModelVersion, Prediction
from sensorflow.storage import Database
from sensorflow.storage.schema import models


def dependencies() -> dict[str, str]:
    try:
        return {p: version(p) for p in ("scikit-learn", "numpy", "scipy", "pandas")}
    except PackageNotFoundError as exc:
        raise ValueError("install the ml extra with uv sync --extra ml") from exc


def synthetic(spec: Experiment) -> tuple[list[float], list[bool]]:
    """A known, reproducible simulation with occasional labeled positive and negative spikes."""
    rng = random.Random(spec.seed)
    values = []
    labels = []
    for i in range(spec.samples):
        fault = rng.random() < 0.06
        cycle = math.sin(math.tau * i / 36)
        spike = rng.choice((-6, 6)) if fault else 0
        values.append(spec.center + spec.spread * (cycle + spike + rng.gauss(0, 0.18)))
        labels.append(fault)
    return values, labels


def features(values: list[float], novelty: bool) -> tuple[Any, list[str]]:
    """A forecasting row for t sees at most t-1. Detection also sees the tested value."""
    pd = import_module("pandas")
    series = pd.Series(values, dtype="float64")
    past = series.shift(1)
    window = past.rolling(LAGS)
    columns = {
        "lag_1": past,
        "lag_2": series.shift(2),
        "lag_8": series.shift(8),
        "prior_mean": window.mean(),
        "prior_std": window.std(ddof=0),
        "delta": past.diff(),
    }
    if novelty:
        columns.update({"observed": series, "innovation": series - past})
    frame = pd.DataFrame(columns).iloc[LAGS:]
    return frame.to_numpy(), list(columns)


@dataclass
class Fitted:
    estimator: Any
    threshold: float | None
    mean: float
    sigma: float
    features: list[str]
    metrics: dict[str, float]
    split: tuple[int, int, int]


@lru_cache(maxsize=8)
def fit(spec: Experiment, series: tuple[float, ...], truth: tuple[bool, ...] | None) -> Fitted:
    dependencies()
    np = import_module("numpy")
    sklearn = import_module("sklearn.metrics")
    novelty = spec.algorithm in NOVELTY
    values = list(series)
    if len(values) < 100 or any(not math.isfinite(v) or abs(v) > 1e12 for v in values):
        raise ValueError("use 100 or more finite, bounded measurements")
    matrix, names = features(values, novelty)
    y = np.asarray(values, dtype=float)[LAGS:]
    a = int(len(matrix) * 0.65)
    b = int(len(matrix) * 0.8)
    train, calibration, test = matrix[:a], matrix[a:b], matrix[b:]
    model = None
    threshold = None
    metrics = {}
    if novelty:
        if truth is None or len(truth) != len(series):
            raise ValueError(
                "novelty evaluation needs boolean anomaly_label metadata for every event"
            )
        labels = np.array(truth, dtype=bool)[LAGS:]
        clean = train[~labels[:a]]
        normal = calibration[~labels[a:b]]
        if len(clean) < 16 or len(normal) < 5 or len(np.unique(labels[b:])) < 2:
            raise ValueError(
                "need normal training and calibration data and both classes in the test split"
            )
        if spec.algorithm == "isolation_forest":
            model = import_module("sklearn.ensemble").IsolationForest(
                n_estimators=80, random_state=spec.seed, n_jobs=1
            )
        else:
            neighbors = import_module("sklearn.neighbors")
            scale = import_module("sklearn.preprocessing").StandardScaler()
            model = import_module("sklearn.pipeline").make_pipeline(
                scale,
                neighbors.LocalOutlierFactor(
                    n_neighbors=min(20, len(clean) - 1), novelty=True, n_jobs=1
                ),
            )
        model.fit(clean)
        threshold = float(np.quantile(-model.score_samples(normal), spec.confidence))
        found = -model.score_samples(test) > threshold
        actual = labels[b:]
        metrics = {
            "precision": float(sklearn.precision_score(actual, found, zero_division=0)),
            "recall": float(sklearn.recall_score(actual, found, zero_division=0)),
            "f1": float(sklearn.f1_score(actual, found, zero_division=0)),
            "false_positive_rate": float(np.mean(found[~actual])),
        }
    else:
        if spec.algorithm == "persistence":
            predicted = test[:, 0]
        else:
            if spec.algorithm == "linear_regression":
                model = import_module("sklearn.linear_model").LinearRegression()
            else:
                model = import_module("sklearn.ensemble").RandomForestRegressor(
                    n_estimators=64, max_depth=8, random_state=spec.seed, n_jobs=1
                )
            model.fit(train, y[:a])
            predicted = model.predict(test)
        metrics = {
            "mae": float(sklearn.mean_absolute_error(y[b:], predicted)),
            "rmse": float(sklearn.root_mean_squared_error(y[b:], predicted)),
        }
    # The middle calibration split is reserved for every algorithm to keep holdouts identical.
    return Fitted(
        model,
        threshold,
        float(np.mean(y[:a])),
        float(np.std(y[:a])),
        names,
        metrics,
        (a, b - a, len(matrix) - b),
    )


def train(db: Database, org: str, spec: Experiment) -> ModelVersion:
    versions = dependencies()
    sensor = next((s for s in db.list_sensors(org) if s.id == spec.sensor_id), None)
    if sensor is None:
        raise ValueError("unknown sensor")
    labels: tuple[bool, ...] | None
    if spec.source == "synthetic":
        data, flags = synthetic(spec)
        labels = tuple(flags)
        simulated = True
    else:
        events = [
            r.raw for r in reversed(db.history(org, sensor_id=spec.sensor_id, limit=spec.samples))
        ]
        if any(e.quality != Quality.GOOD or e.value is None for e in events):
            raise ValueError("history must contain only good samples")
        if any(
            abs((events[i].timestamp - events[i - 1].timestamp).total_seconds() - sensor.interval)
            > 0.05 * sensor.interval
            for i in range(1, len(events))
        ):
            raise ValueError("history must be regularly sampled without gaps")
        data = [e.value for e in events if e.value is not None]
        simulated = any(
            e.source_protocol == "simulator" or e.metadata.get("simulated") for e in events
        )
        raw_flags = [e.metadata.get("anomaly_label") for e in events]
        labels = (
            tuple(bool(x) for x in raw_flags)
            if all(isinstance(x, bool) for x in raw_flags)
            else None
        )
    fitted = fit(spec, tuple(data), labels)
    version_info = ModelVersion(
        id=str(uuid4()),
        sensor_id=spec.sensor_id,
        algorithm=spec.algorithm,
        created_at=utcnow(),
        source=spec.source,
        synthetic=simulated,
        unit=sensor.unit,
        seed=spec.seed,
        train_size=fitted.split[0],
        calibration_size=fitted.split[1],
        test_size=fitted.split[2],
        features=fitted.features,
        threshold=fitted.threshold,
        confidence=spec.confidence,
        versions=versions,
        metrics=fitted.metrics,
    )
    with db.engine.begin() as conn:
        conn.execute(
            insert(models).values(
                org_id=org,
                id=version_info.id,
                sensor_id=spec.sensor_id,
                algorithm=spec.algorithm,
                created_at=version_info.created_at,
                metrics=fitted.metrics,
                training={"spec": spec.model_dump(), "values": data, "labels": labels},
                details=version_info.model_dump(mode="json"),
            )
        )
    return version_info


def registry(db: Database, org: str, limit: int = 100, offset: int = 0) -> list[ModelVersion]:
    with db.engine.connect() as conn:
        return [
            ModelVersion.model_validate(item)
            for item in conn.scalars(
                select(models.c.details)
                .where(models.c.org_id == org)
                .order_by(models.c.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
        ]


def predict(db: Database, org: str, key: str, request: Inference) -> Prediction:
    with db.engine.connect() as conn:
        row = conn.execute(
            select(models.c.details, models.c.training).where(
                models.c.org_id == org, models.c.id == key
            )
        ).first()
    if row is None:
        raise LookupError("model version not found")
    info = ModelVersion.model_validate(row.details)
    if dependencies() != info.versions:
        raise ValueError("dependency versions changed, train a new model")
    snapshot = row.training
    config = Experiment.model_validate(snapshot["spec"])
    trained = fit(
        config, tuple(snapshot["values"]), tuple(snapshot["labels"]) if snapshot["labels"] else None
    )
    values = request.values
    if any(abs(v) > 1e12 for v in values):
        raise ValueError("inference values outside numerical range")
    drift = abs(statistics.fmean(values) - trained.mean) / max(trained.sigma, 1e-9)
    if info.algorithm in NOVELTY:
        if len(values) <= LAGS:
            raise ValueError("provide eight prior samples and an observation")
        x, _ = features(values, True)
        score = float(-trained.estimator.score_samples(x[-1:])[0])
        assert trained.threshold is not None
        return Prediction(
            version=key,
            score=score,
            anomaly=score > trained.threshold,
            explanation=f"Negative sample score {score:.4g} versus calibrated limit {trained.threshold:.4g}",
            drift=drift,
            synthetic=info.synthetic,
        )
    x, _ = features([*values, 0.0], False)
    estimate = (
        values[-1] if trained.estimator is None else float(trained.estimator.predict(x[-1:])[0])
    )
    return Prediction(
        version=key,
        forecast=estimate,
        drift=drift,
        synthetic=info.synthetic,
        explanation=f"One sample ahead in {info.unit}, using the last {LAGS} observations",
    )
