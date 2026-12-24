"""Convenient sensors for SDK applications."""

import re
from uuid import uuid4

from sensorflow.domain import SensorDefinition, SensorEvent, utcnow
from sensorflow.simulator import Generator, Signal


class TemperatureSensor:
    simulated = True

    def __init__(
        self,
        name: str,
        unit: str = "C",
        interval: float = 1.0,
        *,
        device_id: str = "virtual",
        sensor_id: str | None = None,
        base: float = 22,
        seed: int = 42,
    ) -> None:
        signal = Signal(
            id=sensor_id or re.sub("[^a-z0-9]+", "-", name.lower()).strip("-"),
            device_id=device_id,
            name=name,
            sensor_type="temperature",
            unit=unit,
            interval=interval,
            base=base,
            waveform="sine",
            amplitude=2,
            noise=0.12,
        )
        self.definition: SensorDefinition = signal.definition()
        self.generator = Generator(signal, seed, "Virtual bench", uuid4())
        self.index = 0

    async def read(self) -> SensorEvent:
        sample = self.generator.sample(self.index, utcnow())
        self.index += 1
        assert sample is not None
        return sample
