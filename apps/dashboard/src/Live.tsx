import { useState } from "react";
import { Pause, Play, ArrowRight } from "lucide-react";
import { Trend, type Trace } from "./Charts";
import { clock, format } from "./format";
import { eventTime } from "./readings";
import type { Plant } from "./plant";
import type { Sensor } from "./types";
import {
  RegistryOptions,
  Heading,
  Empty,
  Select,
  Status,
  health,
} from "./components";
import { useSensor, NoSensor, Measurements } from "./Sensors";
import { usePalette } from "./palette";

function StreamStats({
  sensor,
  trace,
  feed,
}: {
  sensor: Sensor;
  trace: Trace;
  feed: Plant;
}) {
  const vals = trace.rows
    .filter((r) => r.value !== null && r.raw.quality === "good")
    .map((r) => r.value!);
  return (
    <section className="panel padded">
      <div className="flex justify-between gap-3">
        <h2>{sensor.name}</h2>
        <Status text={health(sensor, trace.rows.at(-1), feed)} />
      </div>
      <dl>
        <dt>Minimum</dt>
        <dd>
          {vals.length ? format(Math.min(...vals)) : "—"} {trace.unit}
        </dd>
        <dt>Mean</dt>
        <dd>
          {vals.length
            ? format(vals.reduce((a, b) => a + b, 0) / vals.length)
            : "—"}{" "}
          {trace.unit}
        </dd>
        <dt>Maximum</dt>
        <dd>
          {vals.length ? format(Math.max(...vals)) : "—"} {trace.unit}
        </dd>
        <dt>Good samples</dt>
        <dd>
          {vals.length} / {trace.rows.length}
        </dd>
      </dl>
      <a href={"#history/" + sensor.id} className="link mt-4">
        View history <ArrowRight size={14} />
      </a>
    </section>
  );
}

function tracesFor(
  items: Sensor[],
  feed: Plant,
  seconds: number,
  color: (index: number) => string,
) {
  const end = Math.max(
    ...items.map(
      (s) =>
        Date.parse(feed.series.get(s.id)?.at(-1)?.raw.timestamp ?? "") || 0,
    ),
  );
  const traces = items.map((s, i) => {
    const rows = feed.series.get(s.id) ?? [];
    const unit = rows.at(-1)?.unit ?? s.unit;
    return {
      name: s.name,
      unit,
      color: color(i),
      rows: rows.filter(
        (r) => eventTime(r) >= end - seconds * 1000 && r.unit === unit,
      ),
    };
  });

  return { traces, end };
}

function LiveHeading({
  frozen,
  toggle,
}: {
  frozen: boolean;
  toggle: () => void;
}) {
  return (
    <Heading
      title="Live monitoring"
      subtitle="Compare two streams · each has its own scale"
    >
      <button onClick={toggle}>
        {frozen ? <Play size={15} /> : <Pause size={15} />}
        {frozen ? "Resume view" : "Freeze view"}
      </button>
    </Heading>
  );
}

function LivePlot({
  traces,
  frozen,
  end,
}: {
  traces: Trace[];
  frozen: boolean;
  end: number;
}) {
  return (
    <>
      <div className="series-key">
        {traces.map(({ name, color, unit, rows }, i) => (
          <span key={i}>
            <i style={{ background: color }} />
            {name}{" "}
            <b className="mono">
              {format(rows.at(-1)?.value)} {unit}
            </b>
          </span>
        ))}
      </div>
      {traces.some((t) => t.rows.length) ? (
        <div className="plot">
          <Trend traces={traces} height={340} />
        </div>
      ) : (
        <Empty>No samples in this interval</Empty>
      )}
      <div className="footnote">
        {frozen ? "Frozen at " : "Latest reading at "}
        {end ? clock(end) + " UTC" : "—"} · Ctrl + scroll to zoom and drag to
        pan · up to 1,200 recent events across all sensors
      </div>
    </>
  );
}

export function LivePage({ plant }: { plant: Plant }) {
  const { sensor, select } = useSensor(plant);
  const { color } = usePalette();
  const [second, compare] = useState(plant.preferredSensors[1]?.id ?? "");
  const [frozen, freeze] = useState<Plant | null>(null);
  const feed = frozen ?? plant;
  const [seconds, range] = useState("60");
  if (!sensor)
    return (
      <>
        <Heading title="Live monitoring" />
        <NoSensor />
      </>
    );
  const comparison =
    second === sensor.id ? undefined : plant.sensorById.get(second);
  const items = comparison ? [sensor, comparison] : [sensor];

  const { traces, end } = tracesFor(items, feed, Number(seconds), color);
  return (
    <>
      <LiveHeading
        frozen={!!frozen}
        toggle={() => freeze(frozen ? null : plant)}
      />
      <section className="panel">
        <div className="panel-head">
          <div className="actions">
            {select}
            <Select
              label="Compare with"
              value={comparison?.id ?? ""}
              onChange={compare}
            >
              <option value="">No comparison</option>
              <RegistryOptions items={plant.sensors} exclude={sensor.id} />
            </Select>
          </div>
          <Select label="Time window" value={seconds} onChange={range}>
            {[15, 30, 60, 120].map((n) => (
              <option key={n} value={n}>
                Last {n}s
              </option>
            ))}
          </Select>
        </div>
        <LivePlot traces={traces} frozen={!!frozen} end={end} />
      </section>
      <div className="two-col">
        {items.map((sensor, i) => (
          <StreamStats
            key={sensor.id}
            sensor={sensor}
            trace={traces[i]}
            feed={feed}
          />
        ))}
      </div>
      <section className="panel">
        <div className="panel-head">
          <h2>{sensor.name} · Recent readings</h2>
        </div>
        <Measurements
          plant={feed}
          sensor={sensor}
          rows={feed.series.get(sensor.id) ?? []}
        />
      </section>
    </>
  );
}
