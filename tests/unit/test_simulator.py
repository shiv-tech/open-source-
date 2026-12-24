from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from sensorflow.domain import Device, Quality
from sensorflow.simulator import Scenario, Signal, Simulation, load_scenario, scenario_names
from sensorflow.simulators import TemperatureSensor

T0 = datetime(2026, 1, 1, tzinfo=UTC)


def scenario(**kw):
    return Scenario(
        id="plant",
        name="Test",
        devices=(Device(id="d", name="Bench", simulated=True),),
        signals=(
            Signal(id="s", device_id="d", name="Signals", sensor_type="custom", unit="u", **kw),
        ),
    )


@pytest.mark.parametrize("name", scenario_names())
def test_reproducibility_and_cadence(name):
    config = load_scenario(name)
    run = uuid4()
    simulation = Simulation(config, start=T0, run_id=run)
    first = simulation.advance(0)
    assert len(first) == len(config.signals)
    assert all(e.metadata["simulated"] for e in first)
    assert simulation.next_time == 1
    assert first + simulation.advance(25) == Simulation(config, start=T0, run_id=run).advance(25)
    assert simulation.advance(25) == []
    with pytest.raises(ValueError):
        simulation.advance(0)


def test_motor_fault_degrades():
    sim = Simulation(load_scenario("motor"))
    early = sim.advance(60)
    late = sim.advance(160)
    for channel, delta in (("motor-temp", 10), ("motor-vib", 2)):
        assert max(e.value for e in early if e.sensor_id == channel) + delta < max(
            e.value for e in late if e.sensor_id == channel
        )


def test_waveforms_and_faults():
    config = scenario(
        waveform="ramp",
        amplitude=2,
        period=1,
        base=1,
        drift=0.5,
        bias=3,
        spike_probability=1,
        spike_size=2,
        stuck=(1, 3),
        disconnect=(3, 5),
    )
    batch = Simulation(config).advance(5)
    assert [e.value for e in batch] == [6, 6, 6, 18.5]
    assert batch[1].quality == Quality.STALE
    assert [e.sequence_number for e in batch] == [0, 1, 2, 5]
    assert Simulation(scenario(missing_probability=1)).advance(0)[0].quality == Quality.MISSING
    events = Simulation(scenario(reorder_probability=0.5, duplicate_probability=1, delay=2))
    assert not events.advance(1)
    delivered = events.advance(22)
    assert len({e.event_id for e in delivered}) * 2 == len(delivered)
    assert [e.timestamp for e in delivered] != sorted(e.timestamp for e in delivered)
    assert [e.received_at for e in delivered] == sorted(e.received_at for e in delivered)
    assert len(Simulation(scenario(interval=0.25)).advance(1)) == 5


def test_invalid_scenarios(tmp_path):
    with pytest.raises(ValidationError):
        scenario(stuck=(2, 1))
    with pytest.raises(ValueError):
        Simulation(scenario(), start=datetime(2026, 1, 1))
    with pytest.raises(ValueError):
        load_scenario("../something")
    config = scenario()
    path = tmp_path / "test.yaml"
    path.write_text(config.model_dump_json())
    assert load_scenario(path) == config
    for bad in [
        [*config.devices, *config.devices],
        [Device(id="d", name="Live")],
        [Device(id="other", name="Sim", simulated=True)],
    ]:
        with pytest.raises(ValidationError):
            Scenario.model_validate(config.model_dump() | {"devices": bad})
    path.write_text(" " * (1024**2 + 1))
    with pytest.raises(ValueError):
        load_scenario(path)


async def test_convenience_sensor():
    sensor = TemperatureSensor("Motor Temperature")
    assert sensor.definition.id == "motor-temperature"
    assert (await sensor.read()).sequence_number == 0
    assert (await sensor.read()).sequence_number == 1
