"""Composition root for the local service."""

import asyncio
import logging
from contextlib import suppress
from datetime import timedelta
from typing import Literal

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from sensorflow.alerts.notifications import dispatch, providers
from sensorflow.alerts.service import seed_rules, tick
from sensorflow.core import Settings
from sensorflow.domain import Contract, utcnow
from sensorflow.ingestion import Hub, Ingestor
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


class Runtime:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.db = Database(settings.db_url)
        self.hub = Hub()
        self.ingest = Ingestor(settings, self.db, self.hub)
        self.sim = Simulation(load_scenario(settings.scenario), settings.seed)
        self.task: asyncio.Task[None] | None = None
        self.lock = asyncio.Lock()
        self.paused = False
        self.org = "local"
        self.providers = providers(settings)
        self.maintenance: asyncio.Task[None] | None = None

    async def open(self) -> None:
        self.settings.home.mkdir(parents=True, mode=0o700, exist_ok=True)
        await asyncio.to_thread(self.db.initialize)
        self.ingest.start()
        self.maintenance = asyncio.create_task(self._maintain())
        if self.settings.demo:
            await self.control("start", warmup=True)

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
            sensor_ids=[s.id for s in scenario.signals],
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
                if action != "stop":
                    await asyncio.to_thread(
                        self.db.register,
                        self.org,
                        config.devices,
                        [s.definition() for s in config.signals],
                    )
                    if self.settings.demo and config.id == "motor":
                        await asyncio.to_thread(seed_rules, self.db, self.org)
                    # Seed one real minute of virtual history only on first launch.
                    history = await asyncio.to_thread(
                        self.db.history, self.org, sensor_id=config.signals[0].id, limit=1
                    )
                    seconds = 60 if warmup and not history else 0
                    self.sim = Simulation(
                        config, self.settings.seed, utcnow() - timedelta(seconds=seconds)
                    )
                    await self.ingest.submit(self.org, self.sim.advance(seconds))
                    self.task = asyncio.create_task(self._simulate())
            status = self.status()
            self.hub.broadcast(self.org, "system", status.model_dump_json())
            return status

    async def _simulate(self) -> None:
        while True:
            if self.paused:
                await asyncio.sleep(0.1)
                self.sim.start = utcnow() - timedelta(seconds=self.sim.elapsed)
                continue
            due = self.sim.start + timedelta(seconds=self.sim.next_time)
            await asyncio.sleep(max(0, (due - utcnow()).total_seconds()))
            if not self.paused:
                await self.ingest.submit(self.org, self.sim.advance(self.sim.next_time))

    def _organizations(self) -> list[str]:
        with self.db.engine.connect() as conn:
            return list(conn.scalars(select(organizations.c.id)))

    async def _maintain(self) -> None:
        while True:
            await asyncio.sleep(1)
            try:
                for org in await asyncio.to_thread(self._organizations):
                    for message in await asyncio.to_thread(tick, self.db, org):
                        self.hub.broadcast(org, "alerts", message)
                await dispatch(self.db, self.providers)
            except (SQLAlchemyError, OSError) as exc:
                logging.getLogger(__name__).warning(
                    "advisory checks unavailable", extra={"reason": type(exc).__name__}
                )

    async def close(self) -> None:
        if self.maintenance:
            self.maintenance.cancel()
            with suppress(asyncio.CancelledError):
                await self.maintenance
            self.maintenance = None
        await self.control("stop")
        await self.ingest.stop()
        await asyncio.to_thread(self.db.close)
