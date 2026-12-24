from datetime import timedelta
from uuid import uuid4

import pytest

from sensorflow.core import Settings
from sensorflow.ml import NOVELTY, Experiment, Inference
from sensorflow.ml import experiment as ml
from sensorflow.storage.schema import models

pytestmark = pytest.mark.optional
np = pytest.importorskip("numpy")
pytest.importorskip("sklearn")
pytest.importorskip("pandas")


@pytest.mark.parametrize(
    "algorithm",
    [
        "isolation_forest",
        "local_outlier_factor",
        "random_forest",
        "linear_regression",
        "persistence",
    ],
)
def test_training_and_rebuild(db, algorithm):
    spec = Experiment(sensor_id="tm1", algorithm=algorithm, seed=42)
    version = ml.train(db, "local", spec)
    assert version.synthetic
    assert (version.train_size, version.calibration_size, version.test_size) == (384, 89, 119)
    assert ml.registry(db, "local") == [version]
    assert not ml.registry(db, "other")
    if algorithm in NOVELTY:
        assert set(version.metrics) == {"precision", "recall", "f1", "false_positive_rate"}
        assert all(0 <= v <= 1 for v in version.metrics.values())
        assert version.threshold is not None
        with pytest.raises(ValueError):
            ml.predict(db, "local", version.id, Inference(values=[0] * 8))
    else:
        assert set(version.metrics) == {"mae", "rmse"}
        assert version.metrics["rmse"] >= version.metrics["mae"] > 0
    req = Inference(values=[25.0, 26.0, 25.0, 24.0, 25.0, 26.0, 25.0, 26.0, 25.0])
    prediction = ml.predict(db, "local", version.id, req)
    assert prediction.advisory and prediction.synthetic
    assert (prediction.score is not None) == (algorithm in NOVELTY)
    assert (prediction.forecast is not None) == (algorithm not in NOVELTY)
    if algorithm == "persistence":
        assert prediction.forecast == 25.0
    ml.fit.cache_clear()
    assert ml.predict(db, "local", version.id, req) == prediction
    assert ml.predict(db, "local", version.id, Inference(values=[99.0] * 9)).drift > 3
    with pytest.raises(LookupError):
        ml.predict(db, "other", version.id, req)


def test_no_future_leakage():
    s = Experiment(sensor_id="tm1", algorithm="linear_regression")
    x, y = ml.synthetic(s)
    assert (x, y) == ml.synthetic(s)
    future = [*x[:550], *([1000.0] * 50)]
    base, _ = ml.features(x, False)
    changed, _ = ml.features(future, False)
    np.testing.assert_allclose(base[:543], changed[:543])
    assert not np.array_equal(base[543:], changed[543:])
    original = ml.fit(s, tuple(x), tuple(y))
    altered = ml.fit(s, tuple(future), tuple(y))
    np.testing.assert_allclose(original.estimator.coef_, altered.estimator.coef_)
    assert original.metrics != altered.metrics


def test_history_and_restrictions(db, event, monkeypatch):
    history = Experiment(sensor_id="tm1", algorithm="persistence", source="history")
    with pytest.raises(ValueError):
        ml.train(db, "local", history)
    with pytest.raises(ValueError):
        ml.train(db, "nonexistent", history)
    points = [
        event.model_copy(
            update={
                "event_id": uuid4(),
                "timestamp": event.timestamp + timedelta(seconds=i),
                "sequence_number": i,
                "value": float(i),
            }
        )
        for i in range(120)
    ]
    db.commit("local", points, Settings())
    info = ml.train(db, "local", history)
    assert info.metrics["mae"] == 1.0
    assert not info.synthetic and info.source == "history"
    with pytest.raises(ValueError, match="anomaly_label"):
        ml.train(db, "local", history.model_copy(update={"algorithm": "local_outlier_factor"}))
    with pytest.raises(ValueError, match="both classes"):
        ml.fit(
            history.model_copy(update={"algorithm": "isolation_forest"}),
            tuple(range(100)),
            (False,) * 100,
        )
    with pytest.raises(ValueError):
        ml.predict(db, "local", info.id, Inference(values=[1e20] * 8))
    db.commit(
        "local",
        [
            event.model_copy(
                update={"event_id": uuid4(), "timestamp": event.timestamp + timedelta(seconds=300)}
            )
        ],
        Settings(),
    )
    with pytest.raises(ValueError, match="regularly sampled"):
        ml.train(db, "local", history)
    with db.engine.begin() as conn:
        conn.execute(
            models.update().values(details=info.model_dump(mode="json") | {"versions": {}})
        )
    with pytest.raises(ValueError, match="versions changed"):
        ml.predict(db, "local", info.id, Inference(values=[24] * 9))

    def absent(*args):
        raise ml.PackageNotFoundError("missing")

    monkeypatch.setattr(ml, "version", absent)
    with pytest.raises(ValueError, match="ml extra"):
        ml.dependencies()


def test_model_endpoints(api):
    api.post("/api/v1/simulator/pause")
    resp = api.post(
        "/api/v1/models/train", json={"sensor_id": "motor-temp", "algorithm": "persistence"}
    )
    assert resp.status_code == 201
    key = resp.json()["id"]
    assert api.get("/api/v1/models").json() == [resp.json()]
    body = {"values": [1, 2, 3, 4, 5, 6, 7, 8]}
    assert api.post(f"/api/v1/models/{key}/predict", json=body).json()["forecast"] == 8
    assert api.post("/api/v1/models/unknown/predict", json=body).status_code == 404
    result = api.get("/api/v1/maintenance/motor-temp?upper_limit=1").json()
    assert result["simulated"] and result["advisory"] and result["seconds_to_limit"] == 0
    assert api.get("/api/v1/maintenance/unknown?upper_limit=8").status_code == 404
    api.post("/api/v1/simulator/start?scenario=water")
    assert api.get("/api/v1/maintenance/water-1?upper_limit=5").status_code == 422
