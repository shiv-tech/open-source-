"""Example local plugin. Both inputs are constant synthetic environmental readings."""

import math

from pydantic import Field

from sensorflow.domain import Contract, SensorDefinition, SensorEvent, utcnow


class Environment(Contract):
    celsius: float = Field(default=20, ge=-40, le=50)
    humidity: float = Field(default=50, gt=0, le=100)
    interval: float = Field(default=1, ge=0.001, le=3600)


class DewPoint:
    def __init__(self, environment: Environment) -> None:
        self.environment = environment
        self.definition = SensorDefinition(
            id="dew-point",
            name="Dew point",
            device_id="virtual",
            sensor_type="dew_point",
            unit="C",
            interval=environment.interval,
        )
        self.index = 0

    async def read(self) -> SensorEvent:
        t, rh = self.environment.celsius, self.environment.humidity
        a, b = 17.62, 243.12
        gamma = math.log(rh / 100) + a * t / (b + t)
        value = b * gamma / (a - gamma)
        event = SensorEvent(
            device_id=self.definition.device_id,
            sensor_id=self.definition.id,
            sensor_type=self.definition.sensor_type,
            value=value,
            unit=self.definition.unit,
            timestamp=utcnow(),
            sequence_number=self.index,
            source_protocol="simulator",
            metadata={"simulated": True, "air_C": t, "relative_humidity_pct": rh},
        )
        self.index += 1
        return event


class Factory:
    name = "dewpoint"

    def create(self, **options: object) -> DewPoint:
        return DewPoint(Environment.model_validate(options))


plugin = Factory()
