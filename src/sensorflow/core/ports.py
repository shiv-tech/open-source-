"""Small structural contracts. Plugins need no framework-specific base class."""

from collections.abc import AsyncIterator, Sequence
from typing import Protocol, runtime_checkable

from sensorflow.domain import Reading, SensorDefinition, SensorEvent


class InvalidStoredState(Exception):
    """A valid input requires a stored record to be repaired before it can commit."""


@runtime_checkable
class Sensor(Protocol):
    @property
    def definition(self) -> SensorDefinition: ...

    async def read(self) -> SensorEvent: ...


@runtime_checkable
class DataSource(Protocol):
    def events(self) -> AsyncIterator[SensorEvent]: ...


@runtime_checkable
class ProtocolAdapter(DataSource, Protocol):
    async def connect(self) -> None: ...
    async def close(self) -> None: ...


@runtime_checkable
class DataProcessor(Protocol):
    def process(self, reading: Reading) -> Reading: ...


@runtime_checkable
class StorageBackend(Protocol):
    def store(self, organization: str, readings: Sequence[Reading]) -> list[Reading]: ...
    def close(self) -> None: ...


@runtime_checkable
class MessageBroker(Protocol):
    async def publish(self, organization: str, event: SensorEvent) -> None: ...
    async def close(self) -> None: ...


@runtime_checkable
class AnomalyDetector(Protocol):
    def score(self, value: float, history: Sequence[float]) -> float: ...


@runtime_checkable
class AlertRule(Protocol):
    def matches(self, reading: Reading) -> bool: ...


@runtime_checkable
class NotificationProvider(Protocol):
    async def send(self, *, subject: str, detail: str) -> None: ...


@runtime_checkable
class Plugin(Protocol):
    @property
    def name(self) -> str: ...

    def create(self, **options: object) -> object: ...
