"""Trusted extensions, always selected in Python. Discovery does not import entry points."""

import re
from dataclasses import dataclass
from importlib.metadata import EntryPoint, entry_points
from typing import Any, NamedTuple, cast

from sensorflow.core.ports import (
    AnomalyDetector,
    DataProcessor,
    NotificationProvider,
    Plugin,
    ProtocolAdapter,
    Sensor,
    StorageBackend,
)


@dataclass(frozen=True)
class Kind[T]:
    group: str
    contract: type[Any]


SENSOR: Kind[Sensor] = Kind("sensorflow.sensors", Sensor)
PROTOCOL: Kind[ProtocolAdapter] = Kind("sensorflow.protocols", ProtocolAdapter)
STORAGE: Kind[StorageBackend] = Kind("sensorflow.storage", StorageBackend)
FILTER: Kind[DataProcessor] = Kind("sensorflow.filters", DataProcessor)
DETECTOR: Kind[AnomalyDetector] = Kind("sensorflow.detectors", AnomalyDetector)
NOTIFIER: Kind[NotificationProvider] = Kind("sensorflow.notifications", NotificationProvider)
GROUPS = frozenset(k.group for k in (SENSOR, PROTOCOL, STORAGE, FILTER, DETECTOR, NOTIFIER))


class Extension(NamedTuple):
    group: str
    name: str
    distribution: str


def _safe(name: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", name))


def _discover() -> list[tuple[Extension, EntryPoint]]:
    found = []
    for ep in entry_points():
        if ep.group in GROUPS and ep.dist and _safe(ep.name) and _safe(ep.dist.name):
            found.append((Extension(ep.group, ep.name, ep.dist.name), ep))
    return found


def discover() -> list[Extension]:
    """Return metadata only, including any name collisions."""
    return sorted(info for info, _ in _discover())


class Registry:
    """Process-local allowlist of factories, typed by the port they implement."""

    def __init__(self) -> None:
        self._factories: dict[tuple[str, str], Plugin] = {}

    def register[T](self, kind: Kind[T], plugin: Plugin) -> None:
        if not isinstance(plugin, Plugin) or not _safe(plugin.name):
            raise ValueError("expected a named SensorFlow plugin factory")
        key = (kind.group, plugin.name)
        if key in self._factories:
            raise ValueError("plugin already registered")
        self._factories[key] = plugin

    def load[T](self, kind: Kind[T], name: str, *, distribution: str) -> None:
        """Import one reviewed local package. Its code has full process privileges."""
        requested = Extension(kind.group, name, distribution)
        matches = [ep for info, ep in _discover() if info == requested]
        if len(matches) != 1:
            raise LookupError("expected exactly one matching installed plugin")
        factory = matches[0].load()
        if not isinstance(factory, Plugin) or factory.name != name:
            raise ValueError("entry point and factory must declare the same name")
        self.register(kind, factory)

    def create[T](self, kind: Kind[T], name: str, /, **options: object) -> T:
        factory = self._factories.get((kind.group, name))
        if factory is None:
            raise LookupError("register or explicitly load this plugin first")
        instance = factory.create(**options)
        if not isinstance(instance, kind.contract):
            raise TypeError(f"plugin must implement {kind.contract.__name__}")
        return cast(T, instance)
