"""Operator-specified read-only sources. Never enumerate a network or a device."""

import asyncio
import json
import logging
import math
import random
from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator
from contextlib import aclosing
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator

from sensorflow.domain import Contract, Device, SensorDefinition, SensorEvent, utcnow

log = logging.getLogger(__name__)
MAX_MESSAGE = 65536


class DriverUnavailable(RuntimeError):
    """An optional transport driver was not installed."""


class SourceConfig(Contract):
    protocol: Literal["mqtt", "modbus_tcp", "modbus_rtu", "opcua", "serial", "http", "websocket"]
    authorized: Literal[True]
    device: Device
    sensor: SensorDefinition
    endpoint: str = Field(min_length=1, max_length=512)
    timeout: float = Field(default=5, ge=0.05, le=120)
    retry_delay: float = Field(default=0.5, ge=0.01, le=60)
    max_retries: int | None = Field(default=None, ge=0, le=1000)
    topic: str | None = Field(default=None, max_length=256)
    node_id: str | None = Field(default=None, max_length=256)
    input_register: int | None = Field(default=None, ge=0, le=65535)
    unit_id: int = Field(default=1, ge=1, le=247)
    baudrate: int = Field(default=9600, ge=300, le=4_000_000)
    scale: float = 1.0
    offset: float = 0.0
    username: str | None = None
    password: SecretStr | None = None

    def _check_serial(self) -> None:
        if "://" in self.endpoint or not (
            self.endpoint.startswith("/dev/")
            or (self.endpoint.startswith("COM") and self.endpoint[3:].isdigit())
        ):
            raise ValueError("use an explicit local serial port")
        if ".." in self.endpoint:
            raise ValueError("invalid serial path")

    def _check_network(self) -> None:
        parsed = urlsplit(self.endpoint)
        schemes = {
            "mqtt": ("mqtt", "mqtts"),
            "http": ("http", "https"),
            "websocket": ("ws", "wss"),
            "opcua": ("opc.tcp",),
            "modbus_tcp": ("tcp",),
        }
        if (
            parsed.scheme not in schemes[self.protocol]
            or not parsed.hostname
            or parsed.username is not None
            or parsed.fragment
        ):
            raise ValueError("supply an explicit endpoint without embedded credentials")
        if self.protocol in {"mqtt", "modbus_tcp"} and (
            parsed.path not in {"", "/"} or parsed.query
        ):
            raise ValueError("use a single hostname and port")
        if parsed.port == 0 or parsed.netloc.endswith(":"):
            raise ValueError("invalid port")

    @model_validator(mode="after")
    def check_target(self) -> Self:
        if self.device.id != self.sensor.device_id:
            raise ValueError("sensor and configured device must match")
        if self.protocol in ("serial", "modbus_rtu"):
            self._check_serial()
        else:
            self._check_network()
        if self.protocol == "mqtt" and (not self.topic or any(c in self.topic for c in "+#")):
            raise ValueError("one explicit MQTT topic is required")
        if self.protocol == "opcua" and not self.node_id:
            raise ValueError("an explicit OPC UA node is required")
        if self.protocol.startswith("modbus") and self.input_register is None:
            raise ValueError("an input register address is required")
        if self.password and not (self.protocol == "mqtt" and self.endpoint.startswith("mqtts://")):
            raise ValueError("passwords are supported only for MQTT over TLS")
        if self.scale == 0:
            raise ValueError("scale cannot be zero")
        return self


@dataclass
class ConnectionHealth:
    connected: bool = False
    messages: int = 0
    rejected: int = 0
    reconnects: int = 0
    failures: int = 0
    close_failures: int = 0
    last_message: datetime | None = None
    last_error: str | None = None


def decode(payload: object, config: SourceConfig, sequence: int) -> SensorEvent:
    if isinstance(payload, (str, bytes, bytearray)):
        if len(payload) > MAX_MESSAGE:
            raise ValueError("message too large")
        payload = json.loads(payload)
    if isinstance(payload, (float, int)) and not isinstance(payload, bool):
        payload = {"value": payload}
    if not isinstance(payload, dict):
        raise ValueError("expected a number or measurement object")
    sensor = config.sensor
    attrs: dict[str, Any] = {
        "device_id": sensor.device_id,
        "sensor_id": sensor.id,
        "sensor_type": sensor.sensor_type,
        "unit": sensor.unit,
        "timestamp": utcnow(),
        "sequence_number": sequence,
        "location": config.device.location,
    }
    attrs.update(payload)
    attrs.update(source_protocol=config.protocol, received_at=utcnow())
    event = SensorEvent.model_validate(attrs)
    if (event.device_id, event.sensor_id, event.sensor_type, event.unit) != (
        sensor.device_id,
        sensor.id,
        sensor.sensor_type,
        sensor.unit,
    ):
        raise ValueError("unexpected source identity or unit")
    if event.value is not None and (config.scale != 1 or config.offset != 0):
        scaled = event.value * config.scale + config.offset
        if not math.isfinite(scaled):
            raise ValueError("scaled reading out of range")
        event = event.model_copy(
            update={
                "value": scaled,
                "metadata": {
                    **event.metadata,
                    "register_value": event.value,
                    "scale": config.scale,
                    "offset": config.offset,
                },
            }
        )
        event = SensorEvent.model_validate(event.model_dump())
    return event


class Reader(ABC):
    """A single consumer owns the connection. Close the iterator on early exit."""

    polling = False

    def __init__(self, config: SourceConfig) -> None:
        self.config = config
        self.health = ConnectionHealth()
        self.ready = asyncio.Event()
        self._active = False

    @abstractmethod
    async def connect(self) -> None: ...

    @abstractmethod
    async def receive(self) -> object: ...

    @abstractmethod
    async def close(self) -> None: ...

    async def events(self) -> AsyncGenerator[SensorEvent]:
        if self._active:
            raise RuntimeError("source already has a consumer")
        self._active = True
        try:
            async with aclosing(self._read()) as stream:
                async for item in stream:
                    yield item
        finally:
            self._active = False

    async def _disconnect(self) -> None:
        self.health.connected = False
        self.ready.clear()
        try:
            async with asyncio.timeout(self.config.timeout):
                await self.close()
        except Exception as exc:
            # Drivers expose unrelated exception hierarchies. A cleanup error
            # must not replace the read failure or stop a planned reconnect.
            self.health.close_failures += 1
            log.warning(
                "source cleanup failed",
                extra={"sensor_id": self.config.sensor.id, "reason": type(exc).__name__},
            )

    async def _read(self) -> AsyncGenerator[SensorEvent]:
        failures = 0
        cfg = self.config
        while True:
            try:
                async with asyncio.timeout(cfg.timeout):
                    await self.connect()
                self.health.connected = True
                self.ready.set()
                while True:
                    async with asyncio.timeout(cfg.timeout):
                        payload = await self.receive()
                    try:
                        item = decode(payload, cfg, self.health.messages)
                    except (ValueError, TypeError, OverflowError, RecursionError):
                        self.health.rejected += 1
                    else:
                        self.health.messages += 1
                        self.health.last_message = utcnow()
                        self.health.last_error = None
                        failures = 0
                        yield item
                    if self.polling:
                        await asyncio.sleep(cfg.sensor.interval)
            except ImportError as exc:
                raise DriverUnavailable(
                    "install the protocols extra with uv sync --locked --extra protocols"
                ) from exc
            except Exception as exc:
                failures += 1
                self.health.failures += 1
                self.health.last_error = type(exc).__name__
                log.warning(
                    "source unavailable",
                    extra={"sensor_id": cfg.sensor.id, "reason": type(exc).__name__},
                )
                if cfg.max_retries is not None and failures > cfg.max_retries:
                    raise ConnectionError(
                        f"{cfg.protocol} retries exhausted for {cfg.sensor.id}"
                    ) from exc
            finally:
                await self._disconnect()
            self.health.reconnects += 1
            ceiling = min(60.0, cfg.retry_delay * 2 ** min(failures - 1, 16))
            await asyncio.sleep(random.uniform(ceiling / 2, ceiling))


def adapter(config: SourceConfig) -> Reader:
    from sensorflow.protocols.clients import (
        HttpReader,
        ModbusReader,
        MqttReader,
        OpcUaReader,
        SerialReader,
        SocketReader,
    )

    implementations: dict[str, type[Reader]] = {
        "mqtt": MqttReader,
        "modbus_tcp": ModbusReader,
        "modbus_rtu": ModbusReader,
        "opcua": OpcUaReader,
        "serial": SerialReader,
        "http": HttpReader,
        "websocket": SocketReader,
    }
    return implementations[config.protocol](config)
