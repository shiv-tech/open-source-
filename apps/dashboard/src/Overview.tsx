import { usePalette } from "./palette";
import { useState } from "react";
import {
  ArrowDownRight,
  ArrowUpRight,
  ArrowRight,
  Factory,
  Fan,
  Waves,
  Cog,
  Maximize2,
  Minimize2,
  SlidersHorizontal,
} from "lucide-react";
import { type Plant } from "./plant";
import { type Sensor } from "./types";
import { format } from "./format";
import { Empty, Heading, PauseButton, Status, health } from "./components";
import { Sparkline, Trend } from "./Charts";

import { Measurements, signalIcon } from "./Sensors";
import { eventTime } from "./readings";

function change(
  now: number | null | undefined,
  previous: number | null | undefined,
) {
  if (now == null || previous == null || previous === 0) return null;
  return (100 * (now - previous)) / Math.abs(previous);
}

function Difference({ diff, accent }: { diff: number | null; accent: string }) {
  if (diff === null) return null;
  const Icon = diff >= 0 ? ArrowUpRight : ArrowDownRight;
  const direction = diff < 0 ? "Down " : diff > 0 ? "Up " : "Unchanged ";
  return (
    <span
      className="difference"
      title="Change over 15 observations"
      style={{ color: accent }}
    >
      <Icon size={14} />
      <span className="sr-only">{direction}</span>
      {format(Math.abs(diff), 1)}%
    </span>
  );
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
  const diff = change(now, prev);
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
        <Difference diff={diff} accent={accent} />
      </div>
      <Sparkline rows={data} color={accent} id={sensor.id} />
    </a>
  );
}
function Equipment({ plant }: { plant: Plant }) {
  const { devices, inputsByDevice, series } = plant;
  const active = new Set(plant.preferredSensors.map((s) => s.device_id));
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
        const inputs = inputsByDevice.get(d.id) ?? [];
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
function Trends({ plant, items }: { plant: Plant; items: Sensor[] }) {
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
        (r) => eventTime(r) >= end - seconds * 1000,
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

function overviewSubtitle(plant: Plant, items: Sensor[], simulated: boolean) {
  return simulated &&
    plant.sim?.sensor_ids.some((id) => items.some((s) => s.id === id))
    ? plant.sim.name + " · " + plant.sim.sensor_ids.length + " virtual sensors"
    : "Registered sensors";
}

export default function Overview({ plant }: { plant: Plant }) {
  const items = plant.preferredSensors.slice(0, 4);
  const simulated = items.some(
    (s) => plant.deviceById.get(s.device_id)?.simulated,
  );
  return (
    <>
      <Heading
        title="Overview"
        subtitle={overviewSubtitle(plant, items, simulated)}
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
