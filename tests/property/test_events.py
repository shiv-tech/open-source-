from datetime import UTC, datetime

from hypothesis import given
from hypothesis import strategies as st

from sensorflow.domain import SensorEvent


@given(st.floats(allow_nan=False, allow_infinity=False), st.integers(0, 2**63 - 1))
def test_json_does_not_lose_measurements(value, seq):
    event = SensorEvent(
        device_id="well",
        sensor_id="level",
        sensor_type="liquid_level",
        timestamp=datetime(2026, 1, 1, tzinfo=UTC),
        value=value,
        unit="m",
        sequence_number=seq,
    )
    assert SensorEvent.model_validate_json(event.model_dump_json()) == event
