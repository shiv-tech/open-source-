import pytest

from sensorflow.analytics.detectors import Detector, trend
from sensorflow.core import Settings
from sensorflow.simulator import Simulation, load_scenario


@pytest.mark.parametrize("method", ["auto", "dynamic", "zscore", "modified_zscore", "iqr"])
def test_outliers_and_warmup(method):
    detector = Detector(method=method)
    baseline = list(range(16))
    assert detector.assess(8, baseline).reason is None
    assert detector.assess(900, baseline).reason is not None
    assert detector.assess(900, baseline[:5]).reason is None
    assert detector.score(3, [3] * 10) == 0
    assert detector.score(7, [3] * 10) > 3.5
    with pytest.raises(ValueError):
        detector.assess(float("nan"), baseline)


def test_static_and_trend():
    fixed = Detector(method="static", lower=2, upper=5)
    assert fixed.score(2, []) == 0 and fixed.score(6, []) == 1 and fixed.score(-3, []) == 1
    assert Detector(method="trend", threshold=0.25).assess(9, range(9)).reason
    assert trend([4, 2, 0]) == pytest.approx(-2)
    with pytest.raises(ValueError):
        Detector(method="static")
    with pytest.raises(ValueError):
        Detector(lower=2, upper=1)
    with pytest.raises(ValueError):
        trend([1])


def test_simulated_anomalies(db):
    config = load_scenario("motor")
    db.register("local", config.devices, [s.definition() for s in config.signals])
    sim = Simulation(config)
    events = [e for e in sim.advance(135) if e.sensor_id in {"motor-vib", "motor-temp"}]
    result = db.commit("local", events, Settings())
    flags = [r for r in result.readings if r.explanation]
    assert {r.raw.sensor_id for r in flags} == {"motor-temp", "motor-vib"}
    assert all(r.raw.sequence_number > 65 for r in flags)
    assert len(db.history("local", anomalies=True, limit=500)) == len(flags)
