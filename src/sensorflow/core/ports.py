"""Small structural contracts. Plugins need no framework-specific base class."""

from collections.abc import AsyncIterator, Sequence
from typing import Protocol

from sensorflow.domain import Reading, SensorDefinition, SensorEvent


class Sensor(Protocol):
    @property
    def definition(self) -> SensorDefinition: ...

    async def read(self) -> SensorEvent: ...


class DataSource(Protocol):
    def events(self) -> AsyncIterator[SensorEvent]: ...


class ProtocolAdapter(DataSource, Protocol):
    async def connect(self) -> None: ...
    async def close(self) -> None: ...


class DataProcessor(Protocol):
    def process(self, reading: Reading) -> Reading: ...


class StorageBackend(Protocol):
    def store(self, organization: str, readings: Sequence[Reading]) -> list[Reading]: ...
    def close(self) -> None: ...


class MessageBroker(Protocol):
    async def publish(self, organization: str, event: SensorEvent) -> None: ...
    async def close(self) -> None: ...


class AnomalyDetector(Protocol):
    def score(self, value: float, history: Sequence[float]) -> float: ...


class AlertRule(Protocol):
    def matches(self, reading: Reading) -> bool: ...


class NotificationProvider(Protocol):
    async def send(self, *, subject: str, detail: str) -> None: ...


class Plugin(Protocol):
    @property
    def name(self) -> str: ...

    def create(self, **options: object) -> object: ...
