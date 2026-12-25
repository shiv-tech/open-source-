import { usePalette } from "./palette";
import { useState } from "react";
import {
  ArrowDownRight,
  ArrowUpRight,
  ArrowRight,
  Activity,
  Factory,
  Fan,
  Gauge,
  Thermometer,
  Zap,
  Waves,
  Cog,
  Wind,
  Maximize2,
  Minimize2,
  SlidersHorizontal,
  Radio,
} from "lucide-react";
import { type Plant } from "./plant";
import { type Sensor } from "./types";
import { format, clock } from "./format";
import { Empty, Heading, PauseButton, Status, health } from "./components";
import { Sparkline, Trend } from "./Charts";

export function signalIcon(type: string) {
  return (
    (
      {
        temperature: Thermometer,
        pressure: Gauge,
        vibration: Activity,
        rotational_speed: Gauge,
        current: Zap,
        power: Zap,
        voltage: Zap,
        flow_rate: Waves,
        humidity: Wind,
      } as Record<string, typeof Activity>
    )[type] ?? Radio
  );
}

export function activeSensors(plant: Plant) {
  const selected = plant.sim?.sensor_ids ?? [];
  const configured = selected
    .map((id) => plant.sensors.find((s) => s.id === id))
    .filter((s): s is Sensor => !!s);
  return configured.length ? configured : plant.sensors;
}

function Card({
  sensor,
  plant,
  index,
}: {
  sensor: Sensor;
  plant: Plant;
  index: number;
}) {
  const { color } = usePalette();
  const samples = (plant.series.get(sensor.id) ?? []).slice(-40);
  const data = samples.filter((row) => row.unit === samples.at(-1)?.unit);
  const latest = data.at(-1),
    now = latest?.value,
    prev = data.at(-16)?.value;
  const diff =
    now != null && prev != null && prev !== 0
      ? (100 * (now - prev)) / Math.abs(prev)
      : null;
  const Icon = signalIcon(sensor.sensor_type),
    accent = color(index);
  return (
    <a className="panel stat" href={"#sensors/" + sensor.id}>
      <div className="stat-top">
        <span
          className="iconbox"
          style={{ color: accent, background: accent + "18" }}
        >
          <Icon size={17} />
        </span>
        <span>{sensor.name}</span>
      </div>
      <div className="value-line">
        <strong>{format(now, sensor.unit === "rpm" ? 0 : 2)}</strong>
        <span className="unit">{latest?.unit ?? sensor.unit}</span>
        {diff !== null && (
          <span
            className="difference"
            title="Change over 15 observations"
            style={{ color: accent }}
          >
            {diff >= 0 ? (
              <ArrowUpRight size={14} />
            ) : (
              <ArrowDownRight size={14} />
            )}
            <span className="sr-only">
              {diff < 0 ? "Down " : diff > 0 ? "Up " : "Unchanged "}
            </span>
            {format(Math.abs(diff), 1)}%
          </span>
        )}
      </div>
      <Sparkline rows={data} color={accent} id={sensor.id} />
    </a>
  );
}
export function Equipment({ plant }: { plant: Plant }) {
  const { devices, sensors, series } = plant;
  const active = new Set(activeSensors(plant).map((s) => s.device_id));
  const displayed = devices.filter((d) => active.has(d.id));
  return (
    <section className="panel equipment">
      <div className="panel-head">
        <h2>Equipment</h2>
        <a className="link" href="#devices">
          View all <ArrowRight size={15} />
        </a>
      </div>
      {!displayed.length && <Empty>No equipment registered</Empty>}
      {displayed.slice(0, 5).map((d) => {
        const inputs = sensors.filter((s) => s.device_id === d.id);
        const states = inputs.map((s) =>
          health(s, series.get(s.id)?.at(-1), plant),
        );
        const state = states.find((x) => x !== "Online") ?? "Online";
        const Icon = d.id.startsWith("fan")
          ? Fan
          : d.id.startsWith("pump")
            ? Waves
            : d.id.startsWith("motor")
              ? Cog
              : Factory;
        return (
          <a href={"#devices/" + d.id} className="device" key={d.id}>
            <span className="device-icon">
              <Icon size={19} />
            </span>
            <span className="device-info">
              <b>{d.name}</b>
              <small>{inputs.length} sensors</small>
            </span>
            <Status text={state} />
          </a>
        );
      })}
    </section>
  );
}
export function Measurements({
  plant,
  limit = 8,
  sensorId,
}: {
  plant: Plant;
  limit?: number;
  sensorId?: string;
}) {
  const items = plant.rows
    .filter((r) => !sensorId || r.raw.sensor_id === sensorId)
    .slice(-limit)
    .reverse();
  if (!items.length) return <Empty>Waiting for a reading</Empty>;
  return (
    <div className="table-wrap">
      <table className="measurements">
        <thead>
          <tr>
            <th>Time (UTC)</th>
            <th>Sensor</th>
            <th>Device</th>
            <th>Value</th>
            <th>Quality</th>
            <th>Source</th>
          </tr>
        </thead>
        <tbody>
          {items.map(({ raw, value, unit }) => (
            <tr key={raw.event_id}>
              <td className="mono">{clock(raw.timestamp)}</td>
              <td>
                <a href={"#sensors/" + raw.sensor_id}>
                  {plant.sensors.find((s) => s.id === raw.sensor_id)?.name ??
                    raw.sensor_id}
                </a>
              </td>
              <td>
                {plant.devices.find((d) => d.id === raw.device_id)?.name ??
                  raw.device_id}
              </td>
              <td className="mono bright">
                {format(value)} {unit}
              </td>
              <td>
                <Status text={raw.quality} />
              </td>
              <td className="capitalize">
                {raw.source_protocol === "simulator"
                  ? "Simulated"
                  : raw.source_protocol}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
export function Trends({ plant, items }: { plant: Plant; items: Sensor[] }) {
  const { color } = usePalette();
  const [seconds, range] = useState(60);
  const [visible, show] = useState([0, 1]);
  const [large, expand] = useState(false);
  const end = Math.max(
    ...items.map(
      (s) =>
        Date.parse(plant.series.get(s.id)?.at(-1)?.raw.timestamp ?? "") || 0,
    ),
  );
  const traces = visible
    .filter((index) => items[index])
    .map((index) => {
      const sensor = items[index];
      const rows = (plant.series.get(sensor.id) ?? []).filter(
        (r) => Date.parse(r.raw.timestamp) >= end - seconds * 1000,
      );
      return {
        name: sensor.name,
        unit: rows.at(-1)?.unit ?? sensor.unit,
        rows,
        color: color(index),
      };
    });
  return (
    <section
      className={"panel trend" + (large ? " expanded" : "")}
      onKeyDown={(e) => {
        if (e.key === "Escape") expand(false);
      }}
    >
      <div className="panel-head">
        <h2>Signal trends</h2>
        <div className="actions">
          <div className="segment">
            {[15, 30, 60].map((n) => (
              <button
                aria-pressed={n === seconds}
                key={n}
                onClick={() => range(n)}
              >
                {n === 60 ? "1m" : n + "s"}
              </button>
            ))}
          </div>
          <button
            className="icon"
            aria-label={large ? "Collapse chart" : "Expand chart"}
            onClick={() => expand(!large)}
          >
            {large ? <Minimize2 size={17} /> : <Maximize2 size={17} />}
          </button>
        </div>
      </div>
      <div className="legend">
        {items.map((s, index) => (
          <button
            key={s.id}
            aria-pressed={visible.includes(index)}
            onClick={() =>
              show((old) =>
                old.includes(index)
                  ? old.length === 1
                    ? old
                    : old.filter((n) => n !== index)
                  : [...old.slice(-1), index],
              )
            }
          >
            <i style={{ background: color(index) }} />
            {s.name}
          </button>
        ))}
      </div>
      {traces.some((t) => t.rows.length) ? (
        <Trend
          height={large ? Math.max(220, window.innerHeight - 220) : 239}
          traces={traces}
        />
      ) : (
        <Empty>No samples in this interval</Empty>
      )}
    </section>
  );
}

export default function Overview({ plant }: { plant: Plant }) {
  const items = activeSensors(plant).slice(0, 4);
  const simulated = items.some(
    (s) => plant.devices.find((d) => d.id === s.device_id)?.simulated,
  );
  return (
    <>
      <Heading
        title="Overview"
        subtitle={
          simulated &&
          plant.sim?.sensor_ids.some((id) => items.some((s) => s.id === id))
            ? plant.sim.name +
              " · " +
              plant.sim.sensor_ids.length +
              " virtual sensors"
            : "Registered sensors"
        }
      >
        {plant.sim?.enabled && (
          <>
            {simulated && plant.operate && <PauseButton plant={plant} />}
            <a className="button primary" href="#simulator">
              <SlidersHorizontal size={16} />
              Simulator
            </a>
          </>
        )}
      </Heading>
      {items.length > 0 ? (
        <section className="cards">
          {items.map((s, i) => (
            <Card sensor={s} index={i} plant={plant} key={s.id} />
          ))}
        </section>
      ) : (
        <Empty>
          {plant.sim?.enabled
            ? "Start the simulator or register a sensor to begin."
            : "Register a sensor to begin."}
        </Empty>
      )}
      <div className="split-grid">
        <Trends items={items} plant={plant} />
        <Equipment plant={plant} />
      </div>
      <section className="panel">
        <div className="panel-head">
          <h2>Recent measurements</h2>
          <a className="link" href="#sensors">
            Explore sensors <ArrowRight size={15} />
          </a>
        </div>
        <Measurements plant={plant} />
      </section>
    </>
  );
}
