"""Optional distributed transports. The SQL store remains authoritative."""

from collections.abc import Callable
from typing import Literal
from uuid import UUID

from sensorflow.domain import Contract, Identifier, SensorEvent


class Envelope(Contract):
    version: Literal[1] = 1
    organization: Identifier
    event: SensorEvent

    @property
    def key(self) -> bytes:
        return f"{self.organization}/{self.event.sensor_id}".encode()


type Broadcast = Callable[[str, str, str], None]


class Frame(Contract):
    origin: UUID
    organization: Identifier
    topic: Literal["measurements", "alerts", "system"]
    payload: str
