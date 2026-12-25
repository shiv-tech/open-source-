"""Composition root for the local service."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack, suppress
from datetime import timedelta
from typing import Literal

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from sensorflow.alerts.notifications import dispatch, providers
from sensorflow.alerts.service import seed_rules, tick
from sensorflow.auth.service import bootstrap
from sensorflow.core import Settings
from sensorflow.core.tasks import database_call, join
from sensorflow.domain import Contract, SensorEvent, utcnow
from sensorflow.ingestion import Hub, Ingestor
from sensorflow.ingestion.journal import JournalUnavailable
from sensorflow.messaging.kafka import Publisher
from sensorflow.messaging.redis import Relay
from sensorflow.observability import Telemetry
from sensorflow.simulator import Simulation, load_scenario, scenario_names
from sensorflow.storage import Database
from sensorflow.storage.schema import organizations

type Action = Literal["start", "stop", "pause", "resume", "reset"]


class SimulatorState(Contract):
    state: Literal["running", "paused", "stopped"]
    scenario: str
    name: str
    seed: int
    seconds: float
    scenarios: list[str]
    sensor_ids: list[str]
    last_error: str | None = None
    enabled: bool = True


class Runtime:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.providers = providers(settings)
        self.db = Database(settings.db_url, auto_migrate=settings.auto_migrate)
        self.hub = Hub(measurement_batch_size=settings.batch_size)
        self.publisher = Publisher(settings) if settings.kafka_servers else None
        self.metrics = Telemetry(settings)
        self.ingest = Ingestor(settings, self.db, self.hub, self.metrics)
        self.relay = Relay(settings, self.hub, self.metrics) if settings.redis_url else None
        self.controllers: dict[str, SimulatorController] = {}
        self.org = "local"
        self._active = False
        self.maintenance: list[asyncio.Task[None]] = []
        self._closing: asyncio.Task[None] | None = None

    async def open(self, *, worker_only: bool = False) -> None:
        if self._active or (self._closing and not self._closing.done()):
            raise RuntimeError("runtime is already active")
        self._closing = None
        self._active = True
        self.settings.home.mkdir(parents=True, mode=0o700, exist_ok=True)
        await database_call(self.db.initialize)
        if self.settings.bootstrap_user and not self.settings.demo and not worker_only:
            if self.settings.bootstrap_password is None:
                raise ValueError(
                    "SENSORFLOW_BOOTSTRAP_PASSWORD must be supplied with the bootstrap user"
                )
            await database_call(
                bootstrap,
                self.db,
                self.org,
                self.settings.bootstrap_user,
                self.settings.bootstrap_password.get_secret_value(),
            )
        if self.relay:
            self.relay.start(listen=not worker_only)
        if not worker_only:
            self.ingest.start()
            await self.ingest.wait_ready()
        # A slow or retrying notification transport must not block offline and escalation checks.
        self.maintenance = [
            asyncio.create_task(self._periodic(self._timed_alerts, "advisory checks")),
            asyncio.create_task(self._periodic(self._notifications, "notification outbox")),
        ]
        if self.settings.demo:
            await self.simulator(self.org).control("start", warmup=True)

    def simulator(self, org: str) -> "SimulatorController":
        if org not in self.controllers:
            self.controllers[org] = SimulatorController(self, org)
        return self.controllers[org]

    @property
    def maintenance_alive(self) -> bool:
        return bool(self.maintenance) and all(not task.done() for task in self.maintenance)

    def _organizations(self) -> list[str]:
        with self.db.engine.connect() as conn:
            return list(conn.scalars(select(organizations.c.id)))

    async def _timed_alerts(self) -> None:
        for org in await database_call(self._organizations):
            if self.relay and not await self.relay.should_check(org):
                continue
            try:
                updates = await database_call(tick, self.db, org)
            except (ValueError, LookupError, OverflowError) as exc:
                # A damaged configuration or episode belongs to this tenant.
                # Leave it due, report the failed check and keep other tenants moving.
                self.metrics.errors.inc()
                logging.getLogger(__name__).warning(
                    "invalid advisory state", extra={"reason": type(exc).__name__}
                )
                continue
            for message in updates:
                self.hub.broadcast(org, "alerts", message)

    async def _notifications(self) -> None:
        await dispatch(self.db, self.providers)

    async def _periodic(self, run: Callable[[], Awaitable[None]], label: str) -> None:
        while True:
            await asyncio.sleep(1)
            try:
                await run()
            except (SQLAlchemyError, OSError) as exc:
                self.metrics.errors.inc()
                logging.getLogger(__name__).warning(
                    "%s unavailable", label, extra={"reason": type(exc).__name__}
                )

    async def close(self) -> None:
        """Join one ordered shutdown, including after caller cancellation."""
        if self._closing is None:
            self._closing = asyncio.create_task(self._close())
        await join(self._closing)

    async def _close(self) -> None:
        # Register from the outside in. A broken transport cannot strand a pool
        # or tracing provider, and the database outlives the ingestion drain.
        async with AsyncExitStack() as cleanup:
            self._active = False
            cleanup.push_async_callback(asyncio.to_thread, self.metrics.close)
            cleanup.push_async_callback(asyncio.to_thread, self.db.close)
            if self.publisher:
                cleanup.push_async_callback(self.publisher.close)
            if self.relay:
                cleanup.push_async_callback(self.relay.close)
            cleanup.push_async_callback(self.ingest.stop)
            cleanup.callback(self.controllers.clear)
            for controller in reversed(self.controllers.values()):
                cleanup.push_async_callback(controller.control, "stop")

            for task in self.maintenance:
                task.cancel()
            if self.maintenance:
                await asyncio.gather(*self.maintenance, return_exceptions=True)
                self.maintenance.clear()


class SimulatorController:
    """Tenant-specific simulation clock and controls sharing the ingestion port."""

    def __init__(self, runtime: Runtime, org: str) -> None:
        self.org = org
        self.db = runtime.db
        self.ingest = runtime.ingest
        self.hub = runtime.hub
        self.settings = settings = runtime.settings
        self.sim = Simulation(load_scenario(settings.scenario), settings.seed)
        self.task: asyncio.Task[None] | None = None
        self.lock = asyncio.Lock()
        self.paused = False
        self.last_error: str | None = None

    def status(self) -> SimulatorState:
        scenario = self.sim.scenario
        return SimulatorState(
            state="stopped"
            if self.task is None or self.task.done()
            else "paused"
            if self.paused
            else "running",
            scenario=scenario.id,
            name=scenario.name,
            seed=self.settings.seed,
            seconds=self.sim.elapsed,
            scenarios=scenario_names(),
            sensor_ids=[s.id for s in scenario.signals] if self.settings.simulator_enabled else [],
            enabled=self.settings.simulator_enabled,
            last_error=self.last_error,
        )

    async def control(
        self, action: Action, scenario: str | None = None, *, warmup: bool = False
    ) -> SimulatorState:
        async with self.lock:
            if action in {"pause", "resume"}:
                if self.status().state == "stopped":
                    raise ValueError("start the simulator first")
                self.paused = action == "pause"
            else:
                config = load_scenario(scenario) if scenario else self.sim.scenario
                if self.task is not None:
                    self.task.cancel()
                    with suppress(asyncio.CancelledError):
                        await self.task
                    self.task = None
                self.paused = False
                self.last_error = None
                if action != "stop":
                    await database_call(
                        self.db.register,
                        self.org,
                        config.devices,
                        [s.definition() for s in config.signals],
                    )
                    if self.settings.demo and config.id == "motor":
                        await database_call(seed_rules, self.db, self.org)
                    # Seed one real minute of virtual history only on first launch.
                    history = await database_call(
                        self.db.history, self.org, sensor_id=config.signals[0].id, limit=1
                    )
                    seconds = 60 if warmup and not history else 0
                    self.sim = Simulation(
                        config, self.settings.seed, utcnow() - timedelta(seconds=seconds)
                    )
                    pending = self.sim.advance(seconds)
                    try:
                        await self.ingest.submit(self.org, pending)
                    except (asyncio.QueueFull, JournalUnavailable) as exc:
                        self.last_error = type(exc).__name__
                    else:
                        pending = []
                    self.task = asyncio.create_task(self._simulate(pending))
            status = self.status()
            self.hub.broadcast(self.org, "system", status.model_dump_json())
            return status

    async def _simulate(self, pending: list[SensorEvent]) -> None:
        delay = 0.1
        while True:
            if self.paused:
                await asyncio.sleep(0.1)
                self.sim.start = utcnow() - timedelta(seconds=self.sim.elapsed)
                continue
            if not pending:
                due = self.sim.start + timedelta(seconds=self.sim.next_time)
                await asyncio.sleep(max(0, (due - utcnow()).total_seconds()))
                if self.paused:
                    continue
                pending = self.sim.advance(self.sim.next_time)
            try:
                await self.ingest.submit(self.org, pending)
            except (asyncio.QueueFull, JournalUnavailable) as exc:
                # Retain IDs across partial submissions and slow the virtual clock.
                self.last_error = type(exc).__name__
                self.ingest.metrics.reconnects.inc()
                self.ingest.metrics.recent[self.org].reconnects += 1
                await asyncio.sleep(delay)
                delay = min(5.0, delay * 2)
                self.sim.start = utcnow() - timedelta(seconds=self.sim.elapsed)
            except Exception as exc:
                self.last_error = type(exc).__name__
                self.ingest.metrics.errors.inc()
                logging.getLogger(__name__).error(
                    "simulation stopped", extra={"reason": self.last_error}
                )
                return
            else:
                self.last_error = None
                delay = 0.1
                pending = []
