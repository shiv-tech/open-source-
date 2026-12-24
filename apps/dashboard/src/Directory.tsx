import { usePalette } from "./palette";
import { useState } from "react";
import { RegistryForm } from "./Forms";
import {
  ArrowLeft,
  ChevronRight,
  Search,
  RotateCcw,
  Square,
} from "lucide-react";
import { clock, format, type Plant } from "./api";
import {
  Heading,
  Select,
  Empty,
  PauseButton,
  Status,
  health,
} from "./components";
import { signalIcon, Measurements } from "./Overview";
import { Trend } from "./Charts";

export function Directory({
  plant,
  mode,
  id,
}: {
  plant: Plant;
  mode: "sensors" | "devices";
  id?: string;
}) {
  const { color } = usePalette();
  const [query, search] = useState("");
  const sensor = mode === "sensors" && plant.sensors.find((s) => s.id === id);
  const device = mode === "devices" && plant.devices.find((d) => d.id === id);
  if (sensor) {
    const rows = plant.series.get(sensor.id) ?? [];
    const last = rows.at(-1);
    return (
      <>
        <a className="link" href="#sensors">
          <ArrowLeft size={15} />
          All sensors
        </a>
        <Heading
          title={sensor.name}
          subtitle={
            sensor.id +
            " · " +
            sensor.device_id +
            " · " +
            sensor.interval +
            " s interval"
          }
        >
          <Status text={health(sensor, last, plant)} />
        </Heading>
        <section className="panel plot">
          <div className="panel-head">
            <h2>
              {format(last?.value)} {last?.unit ?? sensor.unit}
            </h2>
            <span>{last ? clock(last.raw.timestamp) + " UTC" : ""}</span>
          </div>
          {rows.length ? (
            <Trend
              traces={[
                {
                  name: sensor.name,
                  unit: last?.unit ?? sensor.unit,
                  rows,
                  color: color(0),
                },
              ]}
            />
          ) : (
            <Empty>Waiting for sensor data</Empty>
          )}
        </section>
        <section className="panel">
          <div className="panel-head">
            <h2>Recent measurements</h2>
          </div>
          <Measurements plant={plant} sensorId={id} />
        </section>
      </>
    );
  }
  const listSensors = mode === "sensors" || !!device;
  const entries = (
    listSensors
      ? plant.sensors.filter((s) => !device || s.device_id === device.id)
      : plant.devices
  ).filter((item) =>
    [item.id, item.name, "device_id" in item ? item.device_id : item.location]
      .join(" ")
      .toLowerCase()
      .includes(query.trim().toLowerCase()),
  );
  return (
    <>
      {device && (
        <a className="link" href="#devices">
          <ArrowLeft size={15} />
          All devices
        </a>
      )}
      <Heading
        title={
          device ? device.name : listSensors ? "Sensor explorer" : "Devices"
        }
        subtitle={
          device ? device.location : entries.length + " registered " + mode
        }
      >
        <label className="search">
          <Search size={16} />
          <input
            aria-label="Search registry"
            placeholder="Search name or ID"
            value={query}
            onChange={(e) => search(e.target.value)}
          />
        </label>
        <RegistryForm
          plant={plant}
          sensor={listSensors}
          device={device ? device.id : undefined}
        />
      </Heading>
      <section className="panel registry">
        {entries.map((item) => {
          const s = "device_id" in item ? item : null;
          const Icon = signalIcon(s?.sensor_type ?? "");
          const row = s ? plant.series.get(item.id)?.at(-1) : undefined;
          const simulated = plant.devices.find(
            (d) => d.id === (s?.device_id ?? item.id),
          )?.simulated;
          return (
            <a
              key={item.id}
              className="device"
              href={"#" + (listSensors ? "sensors" : "devices") + "/" + item.id}
            >
              <span className="device-icon">
                <Icon size={19} />
              </span>
              <span className="device-info">
                <b>{item.name}</b>
                <small>
                  {item.id} ·{" "}
                  {"location" in item ? item.location : item.device_id}
                  {simulated ? " · Simulated" : ""}
                </small>
              </span>
              {s && (
                <>
                  <span className="mono">
                    {format(row?.value)} {row?.unit ?? s.unit}
                  </span>
                  <Status text={health(s, row, plant)} />
                </>
              )}
              {!s && (
                <span>
                  {plant.sensors.filter((v) => v.device_id === item.id).length}{" "}
                  sensors
                </span>
              )}
              <ChevronRight size={16} />
            </a>
          );
        })}
        {!entries.length && (
          <Empty>
            {query ? "No matching entries" : "No registrations yet"}
          </Empty>
        )}
      </section>
    </>
  );
}
const scenarioNames: Record<string, string> = {
  motor: "Motor test bench",
  water: "Water treatment",
  manufacturing: "Production line",
  pump: "Pump station",
  hvac: "HVAC system",
  energy: "Energy monitoring",
};
export function SimulatorPage({ plant }: { plant: Plant }) {
  const sim = plant.sim!;
  const [choice, choose] = useState(sim.scenario);
  const busy = plant.control.isPending;
  if (!sim.enabled)
    return (
      <>
        <Heading title="Virtual simulator" />
        <Empty>Simulation is disabled in this deployment.</Empty>
      </>
    );
  return (
    <>
      <Heading
        title="Virtual simulator"
        subtitle="Simulated measurements only. Controls affect local generators."
      >
        <Status text={sim.state[0].toUpperCase() + sim.state.slice(1)} />
      </Heading>
      <section className="panel padded">
        <h2>{sim.name}</h2>
        {sim.last_error && (
          <p role="alert">
            {sim.last_error} ·{" "}
            {sim.state === "stopped"
              ? "Review system health before restarting."
              : "Waiting for ingestion capacity."}
          </p>
        )}
        <p>
          {sim.sensor_ids.length} virtual sensors · Seed {sim.seed} ·{" "}
          {Math.floor(sim.seconds)} seconds of signal time
        </p>
        {plant.operate && (
          <>
            {" "}
            <div className="actions">
              <PauseButton plant={plant} />
              <button
                disabled={busy}
                onClick={() => plant.control.mutate({ action: "reset" })}
              >
                <RotateCcw size={15} />
                Reset
              </button>
              <button
                disabled={busy || sim.state === "stopped"}
                onClick={() => plant.control.mutate({ action: "stop" })}
              >
                <Square size={14} />
                Stop
              </button>
            </div>
            <hr />
            <h2>Scenario</h2>
            <p>
              Starting a scenario resets the signal clock and preserves stored
              history.
            </p>
            <div className="actions">
              <Select label="Scenario" value={choice} onChange={choose}>
                {sim.scenarios.map((name) => (
                  <option key={name} value={name}>
                    {scenarioNames[name] ?? name}
                  </option>
                ))}
              </Select>
              <button
                className="primary"
                disabled={busy}
                onClick={() =>
                  plant.control.mutate({ action: "start", scenario: choice })
                }
              >
                Start scenario
              </button>
            </div>
          </>
        )}
        {choice === "motor" && (
          <p>
            Bearing vibration begins to rise at 65 seconds. Motor temperature
            follows at 68 seconds.
          </p>
        )}
      </section>
      <section className="panel">
        <div className="panel-head">
          <h2>Live samples</h2>
        </div>
        <Measurements plant={plant} />
      </section>
    </>
  );
}
