"""Composition root for the local service."""

import asyncio
from contextlib import suppress
from datetime import timedelta
from typing import Literal

from sensorflow.core import Settings
from sensorflow.domain import Contract, utcnow
from sensorflow.ingestion import Hub, Ingestor
from sensorflow.simulator import Simulation, load_scenario, scenario_names
from sensorflow.storage import Database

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

    async def open(self) -> None:
        self.settings.home.mkdir(parents=True, mode=0o700, exist_ok=True)
        await asyncio.to_thread(self.db.initialize)
        self.ingest.start()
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

    async def close(self) -> None:
        await self.control("stop")
        await self.ingest.stop()
        await asyncio.to_thread(self.db.close)
