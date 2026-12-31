"""Versioned wire contracts. No dependency on transports or storage."""

import math
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Literal, Self
from uuid import UUID, uuid4

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StringConstraints,
    field_validator,
    model_validator,
)

type Identifier = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$")]
type Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
type Unit = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=24)]
type MetadataValue = str | float | int | bool | None
METADATA_TEXT_LIMIT = 512


def utcnow() -> datetime:
    return datetime.now(UTC)


class Quality(StrEnum):
    GOOD = "good"
    UNCERTAIN = "uncertain"
    BAD = "bad"
    MISSING = "missing"
    STALE = "stale"


class SensorType(StrEnum):
    TEMPERATURE = "temperature"
    PRESSURE = "pressure"
    HUMIDITY = "humidity"
    VIBRATION = "vibration"
    FLOW = "flow_rate"
    LEVEL = "liquid_level"
    VOLTAGE = "voltage"
    CURRENT = "current"
    POWER = "power"
    ENERGY = "energy_consumption"
    SPEED = "rotational_speed"
    PROXIMITY = "proximity"
    POSITION = "position"
    GAS = "gas_concentration"
    CUSTOM = "custom"


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class Device(Contract):
    id: Identifier
    name: Label
    location: Label = "Unassigned"
    simulated: bool = False


class SensorDefinition(Contract):
    id: Identifier
    device_id: Identifier
    name: Label
    sensor_type: Identifier
    unit: Unit
    interval: float = Field(default=1.0, ge=0.001, le=86400)


class SensorEvent(Contract):
    """V1 uses UTC and finite readings. A missing sample must be explicitly marked."""

    event_id: UUID = Field(default_factory=uuid4)
    schema_version: Literal[1] = 1
    device_id: Identifier
    sensor_id: Identifier
    sensor_type: Identifier
    timestamp: AwareDatetime
    received_at: AwareDatetime = Field(default_factory=utcnow)
    sequence_number: int = Field(default=0, strict=True, ge=0, le=2**63 - 1)
    value: StrictFloat | None
    unit: Unit
    quality: Quality = Quality.GOOD
    location: Label = "Unassigned"
    metadata: dict[Identifier, MetadataValue] = Field(default_factory=dict, max_length=32)
    source_protocol: Identifier = "sdk"
    calibration_version: Identifier = "raw"

    @field_validator("timestamp", "received_at")
    @classmethod
    def as_utc(cls, value: datetime) -> datetime:
        return value.astimezone(UTC)

    @field_validator("metadata")
    @classmethod
    def bound_metadata(cls, value: dict[str, MetadataValue]) -> dict[str, MetadataValue]:
        for item in value.values():
            if isinstance(item, str) and len(item) > METADATA_TEXT_LIMIT:
                raise ValueError(
                    f"metadata strings must be at most {METADATA_TEXT_LIMIT} characters"
                )
            if isinstance(item, float) and not math.isfinite(item):
                raise ValueError("metadata numbers must be finite")
        return value

    @model_validator(mode="after")
    def check_quality(self) -> Self:
        if (self.value is None) != (self.quality == Quality.MISSING):
            raise ValueError("use a null value if and only if quality is missing")
        return self


class Reading(Contract):
    """A processed measurement always carries its original event."""

    raw: SensorEvent
    value: float | None
    unit: Unit
    late: bool = False
    pipeline: Identifier = "identity"
    lineage: tuple[str, ...] = ()
    anomaly_score: float | None = None
    explanation: str | None = None
